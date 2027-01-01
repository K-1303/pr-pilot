CREATE TABLE IF NOT EXISTS memories (
  id bigserial PRIMARY KEY,
  content text NOT NULL,
  fingerprint text NOT NULL UNIQUE,
  source text NOT NULL CHECK (source IN ('seed', 'edit', 'rejection')),
  source_key text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE drafts ADD COLUMN IF NOT EXISTS learned_at timestamptz;
