CREATE INDEX IF NOT EXISTS drafts_waiting_thread_idx
  ON drafts (pr_ref, id) WHERE status = 'waiting';
