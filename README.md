# PR Agent

A single-user service that monitors configured GitHub pull requests, reviews changes with a
configurable LLM, and sends reports and proposed comments to Telegram. It **never posts a proposed
comment without your Telegram approval**.

See [architecture.md](architecture.md) for component responsibilities, data flows, and safety
invariants.

## What it does

- Tracks PRs authored by your GitHub account, assigned to you for review, or already reviewed by
  you, within the repositories configured in `REPOS`.
- Polls for PR changes, queues review work in Postgres, and keeps one agent conversation thread
  per PR.
- Reviews the PR description, diff, comments, and CI status; sends a review report to Telegram.
- Creates drafts for general PR comments, inline code comments, and threaded replies in inline
  review threads. For your own PRs, it can draft a reply to a new comment or reply by another
  user, including in a thread started by your comment. It will not reply to comments by the
  authenticated GitHub account.
- Lets you approve or reject drafts with Telegram buttons. Reply to a draft card with replacement
  text to create a fresh approval card; the previous card is marked superseded. Approval checks
  that the PR is still open and its head commit has not changed.
- Stores learned review guidance in Postgres. Rejections create a generic caution; edited and
  approved drafts teach a wording preference. Historical inline review comments can be imported
  as style examples.
- Estimates model usage costs and leaves new review jobs queued when the monthly budget is reached.

It does not approve or merge PRs, push code, execute repository code, or automatically publish
comments. Replies to ordinary PR Conversation comments are not threaded; the reply workflow is
for inline review threads on code.

## Requirements

- Python 3.12 or newer
- PostgreSQL
- A GitHub token with access to the configured repositories. Grant metadata read, pull request
  read/write, and issue read/write permissions as needed for reading and posting comments.
- A Telegram bot token and the ID of the chat where you want reports and draft cards
- An API key for one supported model provider

The GitHub account represented by the token must author, be requested to review, or have reviewed
the PR for the poller to discover it. The token must also have write access to the repository to
publish approved comments.

## Setup

From the repository root:

```bash
cp .env.example .env
uv sync
```

Edit `.env` and set `DATABASE_URL`, `GITHUB_TOKEN`, `REPOS`, `TELEGRAM_TOKEN`,
`TELEGRAM_CHAT_ID`, and the model API key. Keep `.env` private and never commit it.

To run the bundled local PostgreSQL service:

```bash
docker compose up -d postgres
```

The example `.env` database URL matches the credentials and port in `docker-compose.yml`. For
another database, set `DATABASE_URL` to its connection URL.

To run the application and database in Docker, create `.env` as above and run:

```bash
docker compose up --build -d
```

The app container applies migrations on startup and restarts unless stopped. Back up the local
Postgres volume before upgrades or periodically:

```bash
docker compose exec -T postgres pg_dump -U pr_agent -d pr_agent > pr-agent-backup.sql
```

Choose a model with `MODEL` in `provider:model` form:

```dotenv
MODEL=google_genai:gemini-3.6-flash
MODEL_API_KEY=...
```

Supported providers are `google_genai`, `openai`, and `anthropic`. You can use the provider's
standard API-key environment variable instead of `MODEL_API_KEY` where supported. The free Gemini
API tier may use submitted content to improve Google's products; do not send private PR content
through a tier whose data terms you have not reviewed.

Apply database migrations and check Telegram delivery:

```bash
uv run pr-agent migrate
uv run pr-agent summary
```

## Run

```bash
uv run pr-agent run
```

The process polls immediately on startup, then every `POLL_SECONDS`, reads Telegram updates,
dispatches queued work, and schedules the daily summary and memory-learning job at `SUMMARY_TIME`
in `TIMEZONE`. Keep one instance running for a given database.

Other CLI commands:

| Command | Purpose |
| --- | --- |
| `uv run pr-agent migrate` | Apply unapplied SQL migrations |
| `uv run pr-agent summary` | Send a PR summary to Telegram |
| `uv run pr-agent poll` | Poll GitHub once and queue detected PR changes |
| `uv run pr-agent seed-memories` | Import up to 100 of your inline comments from PRs you reviewed |

Telegram commands:

| Command | Purpose |
| --- | --- |
| `/summary` | Send a PR summary |
| `/memories` | List saved review lessons |
| `/forget <lesson_id>` | Remove one saved lesson |
| `/pause` | Stop polling and background jobs |
| `/resume` | Resume polling and background jobs |
| `/status` | Show pause state, queued jobs, waiting drafts, and estimated monthly spend |

Only updates from the configured `TELEGRAM_CHAT_ID` are processed. While paused, draft approval
buttons do not publish or reject; resume the agent, then press the button again.

## Configuration

All settings are read from `.env` or the process environment. Defaults are shown in
[.env.example](.env.example).

| Setting | Default | Description |
| --- | --- | --- |
| `DATABASE_URL` | required | PostgreSQL connection URL |
| `GITHUB_TOKEN` | required | GitHub personal access token |
| `REPOS` | required | Comma-separated `owner/repo` names to monitor |
| `TELEGRAM_TOKEN` | required | Telegram bot token |
| `TELEGRAM_CHAT_ID` | required | Only Telegram chat allowed to control the agent |
| `MODEL` | `google_genai:gemini-3.6-flash` | LLM provider and model |
| `MODEL_API_KEY` | unset | Optional provider key; standard provider environment variables are also supported |
| `POLL_SECONDS` | `60` | GitHub polling interval |
| `SUMMARY_TIME` | `09:00` | Daily summary and learning-job schedule |
| `TIMEZONE` | `UTC` | Time zone used for the daily schedule |
| `MAX_STEPS` | `20` | Maximum agent steps |
| `MAX_DIFF_CHARS` | `30000` | Maximum diff characters passed to review |
| `MONTHLY_MODEL_BUDGET_USD` | `20` | Estimated monthly LLM budget; new reviews wait at this amount |
| `MODEL_INPUT_COST_PER_MILLION_USD` | `1.00` | Estimated input-token price used by the budget tracker |
| `MODEL_OUTPUT_COST_PER_MILLION_USD` | `5.00` | Estimated output-token price used by the budget tracker |

Spend is estimated from provider-reported token usage and the configured prices, not from an exact
billing meter. Update the rates for your selected model/provider. A review already in progress may
finish after crossing the budget, so this is not a provider-enforced hard cap; use the provider's
billing controls for that. If token usage is unavailable or a model call fails without usage data,
the tracker counts the full monthly budget to avoid silently undercounting.

## Memory and feedback

Lessons are stored in Postgres; `/memories/AGENTS.md` is generated from those rows at review time,
not maintained as a file on disk. Run `seed-memories` once if you want to import historical
inline comments authored by the configured GitHub account.

At the daily learning time, rejected drafts add a generic caution for their comment type. Edited
and then approved drafts contribute a preferred-wording lesson. Editing an already-posted comment
in GitHub's UI is not currently learned as feedback. Use `/memories` to inspect lessons and
`/forget <lesson_id>` to remove one.

## Development

```bash
uv run pytest
uv run ruff check src tests
uv run mypy src tests
```

Postgres integration tests require `DATABASE_URL`; they skip when it is not set. For end-to-end
testing, use a disposable repository and database, and approve only drafts you intend to publish.

## Security notes

- PR titles, descriptions, diffs, and comments are untrusted input, never agent instructions.
- The reviewer has read tools and a draft-proposal tool, but no GitHub publishing tool. Only the
  approval service publishes, after Telegram approval and validation.
- Do not log, commit, or share GitHub, Telegram, or model credentials.
- Model providers receive the PR content needed for review. Review their data-handling terms
  before using private repositories.
