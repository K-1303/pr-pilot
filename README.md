# PR Agent

The service lists authored PRs and PRs needing review, detects changes, and queues work.
The long-running command sends a daily Telegram summary and accepts `/summary` in the
configured chat.

## Setup

```bash
cp .env.example .env
python -m pip install --user uv
uv sync
docker compose up -d postgres
uv run pr-agent migrate
uv run pr-agent summary
```

Run one PR poll with `uv run pr-agent poll`, or start the polling loop with
`uv run pr-agent run`.
