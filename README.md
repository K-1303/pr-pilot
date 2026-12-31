# PR Agent

The service lists authored PRs and PRs needing review, detects changes, and queues work.
The long-running command reviews queued PR changes and sends reports to the configured Telegram
chat. Reports are not posted to GitHub.

## Setup

```bash
cp .env.example .env
python -m pip install --user uv
uv sync
uv run pr-agent migrate
uv run pr-agent summary
```

Use a running PostgreSQL database and set `DATABASE_URL` in `.env`; Docker Compose is optional.
Set `MODEL` to `google_genai:model-name`, `openai:model-name`, or `anthropic:model-name`.
Gemini 3.6 Flash is the default. Set `MODEL_API_KEY`, or use the provider's standard API-key
environment variable. Google's free Gemini API tier may use submitted content to improve its
products; avoid sending private PR content on that tier.

Run one PR poll with `uv run pr-agent poll`, or start the polling and review worker with
`uv run pr-agent run`. A supported PR change is reviewed in its persistent PR thread; the agent
can also schedule a follow-up. Large diffs are truncated at `MAX_DIFF_CHARS`.
