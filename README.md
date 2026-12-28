# PR Agent

Phase 1 is a read-only command that lists authored PRs and PRs needing review.

## Setup

```bash
cp .env.example .env
python -m pip install --user uv
uv sync
docker compose up -d postgres
uv run pr-agent migrate
uv run pr-agent summary
```
