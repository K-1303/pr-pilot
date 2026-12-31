CREATE UNIQUE INDEX IF NOT EXISTS drafts_active_dedupe_idx
  ON drafts (
    pr_ref,
    head_sha,
    md5(body),
    COALESCE(path, ''),
    COALESCE(line, 0),
    COALESCE(reply_to, 0)
  )
  WHERE status IN ('waiting', 'posting', 'posted');
