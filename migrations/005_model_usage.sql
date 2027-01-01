CREATE TABLE IF NOT EXISTS model_usage (
  run_id uuid PRIMARY KEY,
  model_name text NOT NULL,
  input_tokens bigint NOT NULL CHECK (input_tokens >= 0),
  output_tokens bigint NOT NULL CHECK (output_tokens >= 0),
  estimated_cost_usd numeric(16, 8) NOT NULL CHECK (estimated_cost_usd >= 0),
  recorded_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS model_usage_recorded_at_idx ON model_usage (recorded_at);
