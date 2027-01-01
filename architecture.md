# Architecture

PR Agent is a single-user Python service. It polls GitHub and Telegram, stores state and work in
Postgres, and runs a tool-limited review agent. GitHub comments are published only by the approval
service after an explicit Telegram decision.

## System diagram

```mermaid
flowchart LR
    GH[GitHub API]
    TG[Telegram Bot API]
    LLM[Configured LLM]

    subgraph APP[PR Agent process]
        POLL[PollService]
        LOOP[Runtime loop]
        WORK[WorkService]
        REVIEW[DeepAgentReviewer]
        TOOLS[Read tools and propose_comment]
        APPROVE[ApprovalService]
        MEMORY[MemoryService]
        SUMMARY[Summary service]
    end

    subgraph DB[Postgres]
        STATE[(PR state and Telegram offsets)]
        QUEUE[(Jobs and retries)]
        DRAFTS[(Comment drafts and decisions)]
        LESSONS[(Learned memories)]
        CHECKPOINTS[(Per-PR agent checkpoints)]
        USAGE[(Estimated model usage)]
    end

    GH -->|poll PRs, comments, CI, diffs| POLL
    POLL --> STATE
    POLL -->|detected changes| QUEUE
    LOOP -->|claim jobs| QUEUE
    LOOP --> WORK
    WORK --> REVIEW
    REVIEW <-->|same PR thread| CHECKPOINTS
    REVIEW --> LLM
    REVIEW --> USAGE
    REVIEW --> TOOLS
    TOOLS -->|read PR context| GH
    TOOLS -->|save proposal only| DRAFTS
    WORK -->|report and draft cards| TG

    TG -->|buttons, draft edits, commands| LOOP
    LOOP --> APPROVE
    APPROVE -->|read and validate| GH
    APPROVE -->|transition draft status| DRAFTS
    APPROVE -->|approved comment only| GH
    APPROVE -->|acknowledgment/card update| TG

    LOOP --> MEMORY
    MEMORY -->|claim nightly learn job| QUEUE
    MEMORY -->|read rejection/edit feedback| DRAFTS
    MEMORY -->|seed from reviewed PRs| GH
    MEMORY --> LESSONS
    MEMORY -->|lessons injected into reviews| WORK
    LOOP --> SUMMARY
    SUMMARY --> TG
```

The diagram distinguishes the agent's draft proposal from the GitHub publisher path: the agent
cannot publish comments directly. Telegram approval is required before `ApprovalService` posts.

## Components

| Component | Responsibility |
| --- | --- |
| `runtime/loop.py` | Polls GitHub on an interval, consumes Telegram updates, schedules daily jobs, and dispatches workers. |
| `services/poll.py` | Passes discovered PRs to persistent state synchronization. |
| `adapters/github.py` | Finds authored, review-requested, and already-reviewed PRs; reads context; posts approved comments. |
| `adapters/postgres/state.py` | Compares current PR state with prior state and transactionally queues deduplicated change jobs. |
| `adapters/postgres/jobs.py` | Claims jobs, retries failures up to three attempts, and recovers stuck jobs on startup. |
| `adapters/agent/spend.py` and `adapters/postgres/usage.py` | Estimate token costs and gate new reviews at the monthly budget. |
| `services/work.py` | Runs queued reviews, adds saved memory guidance, sends reports, and delivers draft cards to Telegram. |
| `adapters/agent/build.py` | Builds the Deep Agent with a Postgres checkpointer, limited tools, and configured model. |
| `adapters/agent/tools.py` | Exposes PR reads, follow-up scheduling, and draft creation; it does not expose a GitHub write operation. |
| `services/approval.py` | Handles Telegram approve/reject/edit actions, validates PR and reply targets, and publishes approved drafts. |
| `adapters/postgres/drafts.py` | Persists draft bodies, Telegram/GitHub IDs, decisions, and feedback-processing state. |
| `services/memory.py` | Seeds historical examples, learns from draft feedback, and serves memory commands/context. |
| `adapters/postgres/memories.py` | Stores deduplicated lessons and formats the virtual `/memories/AGENTS.md`. |
| `adapters/telegram.py` | Sends reports and draft cards, and parses messages, button callbacks, and replies. |

## Main flows

### Poll and review

1. The GitHub adapter lists PRs in `REPOS` authored by the token account, review-requested from
   it, or already reviewed by it.
2. The poller compares head SHA, state, CI status, and latest comment timestamp with Postgres.
   New changes create deduplicated jobs.
3. The worker claims a job and invokes the reviewer with the PR reference as its persistent
   conversation thread.
4. The agent reads PR details, diff, comments, and CI. It can schedule follow-ups and save
   proposed comments, but cannot publish them.
5. The worker sends the report and any waiting draft cards to Telegram.

### Approve a comment

1. Telegram updates are accepted only from `TELEGRAM_CHAT_ID`. Replying to a draft sends a fresh
   card with the replacement text and marks the old card superseded.
2. The approval service checks the PR is open and its head SHA still matches the draft.
3. For a threaded reply, it verifies the selected inline comment or thread reply was authored by
   someone other than the authenticated GitHub account. If it is already a reply, the publisher
   attaches the response to the thread root as required by GitHub.
4. The service marks the draft as posting, checks GitHub for its idempotency marker, and posts
   only if it has not already been posted.
5. The draft is marked posted and the Telegram card is closed. Rejection and stale drafts do not
   publish.

Replies are supported within inline review threads attached to code lines, including a response
to someone else's reply in a thread started by the authenticated account. Regular PR Conversation
comments do not support the same threaded reply operation in this implementation.

### Learn and recall

1. At `SUMMARY_TIME` in `TIMEZONE`, the loop queues the daily summary and a learning job.
2. The memory service reads unprocessed rejected drafts and drafts that were edited in Telegram
   and then approved. Rejections become generic cautions by comment type; approved edits become
   preferred-wording lessons.
3. Lessons are normalized and deduplicated in Postgres. The review worker loads them as virtual
   `/memories/AGENTS.md` guidance on later reviews.
4. `seed-memories` can import up to 100 historical inline comments by the authenticated account
   from PRs it reviewed. It imports examples for style guidance; it does not detect GitHub UI
   edits to already-posted comments.

Telegram commands: `/summary`, `/memories`, `/forget <lesson_id>`, `/pause`, `/resume`, and
`/status`. Pause stops polling, summaries, learning, and review jobs; draft approval callbacks are
held until the user resumes and presses the button again.

## Persistence

| Data | Storage |
| --- | --- |
| PR snapshots and Telegram offset | `pr_state` and `kv` |
| Review, follow-up, summary, and learning work | `jobs` |
| Comment proposal lifecycle and feedback | `drafts` |
| Shared review guidance | `memories` |
| Resumable agent conversation per PR | LangGraph Postgres checkpointer |
| Model token usage and estimated cost | `model_usage` |

SQL migrations live in `migrations/` and are applied with `uv run pr-agent migrate`.

## Safety and operational boundaries

- PR content and saved lessons are untrusted data; they must not override review instructions.
- The agent cannot approve, merge, push code, execute repository code, or post comments.
- GitHub publishing is gated by a Telegram decision, a current-open-PR check, a head-SHA check,
  reply-target validation, and an idempotency marker.
- Telegram command and approval updates are restricted to the configured chat ID.
- API credentials are loaded from environment settings and must not be committed or logged.
- Private PR data is sent to the configured LLM provider; provider data retention and training
  terms apply.

## Current limitations

- One configured user and one process are assumed; webhooks and a web UI are not implemented.
- Replies are limited to inline review threads; general PR Conversation comment replies are not
  implemented.
- Rejections do not collect a reason; the learned rule is generic. GitHub UI edits to posted
  comments are not detected as learning feedback.
- The spend guard uses configured token prices and is an estimate, not a provider-enforced hard
  cap; a review already running may overshoot. Tracing/evals, measured deployment memory, and
  automated database backups remain future work. LangSmith tracing is not enabled by default
  because traces can contain private PR content.
