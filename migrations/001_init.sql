CREATE TABLE IF NOT EXISTS jobs (
  id bigserial PRIMARY KEY,
  kind text NOT NULL,
  thread_id text NOT NULL,
  payload jsonb NOT NULL DEFAULT '{}',
  dedupe_key text UNIQUE,
  run_at timestamptz NOT NULL DEFAULT now(),
  attempts int NOT NULL DEFAULT 0,
  status text NOT NULL DEFAULT 'pending',
  locked_at timestamptz
);

CREATE TABLE IF NOT EXISTS pr_state (
  ref text PRIMARY KEY,
  role text NOT NULL,
  head_sha text,
  state text,
  ci_status text,
  last_comment_at timestamptz
);

CREATE TABLE IF NOT EXISTS drafts (
  id bigserial PRIMARY KEY,
  pr_ref text NOT NULL REFERENCES pr_state(ref),
  head_sha text NOT NULL,
  body text NOT NULL,
  final_body text,
  path text,
  line int,
  reply_to bigint,
  status text NOT NULL DEFAULT 'waiting',
  message_id bigint,
  external_id text,
  decided_at timestamptz
);

CREATE TABLE IF NOT EXISTS kv (
  key text PRIMARY KEY,
  value jsonb NOT NULL
);
