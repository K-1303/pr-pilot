from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb

from pr_agent.domain.models import Job


class PostgresJobQueue:
    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    def enqueue(
        self,
        kind: str,
        thread_id: str,
        payload: dict[str, str],
        dedupe_key: str,
        run_at: datetime | None = None,
    ) -> None:
        with psycopg.connect(self._database_url) as connection:
            connection.execute(
                """
                INSERT INTO jobs (kind, thread_id, payload, dedupe_key, run_at)
                VALUES (%s, %s, %s, %s, COALESCE(%s, now()))
                ON CONFLICT (dedupe_key) DO NOTHING
                """,
                (kind, thread_id, Jsonb(payload), dedupe_key, run_at),
            )

    def reset_stuck(self) -> None:
        with psycopg.connect(self._database_url) as connection:
            connection.execute(
                """
                UPDATE jobs
                SET status = CASE WHEN attempts >= 3 THEN 'failed' ELSE 'pending' END,
                    locked_at = NULL
                WHERE status = 'running'
                """
            )

    def claim(self, kind: str | None = None, thread_id: str | None = None) -> Job | None:
        with psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                """
                UPDATE jobs
                SET status = 'running', locked_at = now(), attempts = attempts + 1
                WHERE id = (
                  SELECT id FROM jobs
                  WHERE status = 'pending' AND run_at <= now() AND attempts < 3
                    AND (%s::text IS NULL OR kind = %s)
                    AND (%s::text IS NULL OR thread_id = %s)
                  ORDER BY run_at
                  FOR UPDATE SKIP LOCKED
                  LIMIT 1
                )
                RETURNING id, kind, thread_id, payload, attempts
                """,
                (kind, kind, thread_id, thread_id),
            ).fetchone()
        if row is None:
            return None
        return Job(
            id=row[0],
            kind=row[1],
            thread_id=row[2],
            payload=row[3],
            attempts=row[4],
        )

    def complete(self, job_id: int) -> None:
        with psycopg.connect(self._database_url) as connection:
            connection.execute(
                "UPDATE jobs SET status = 'done', locked_at = NULL WHERE id = %s",
                (job_id,),
            )

    def retry(self, job: Job) -> None:
        delay_seconds = 10 * (2 ** (job.attempts - 1))
        with psycopg.connect(self._database_url) as connection:
            connection.execute(
                """
                UPDATE jobs
                SET status = CASE WHEN attempts >= 3 THEN 'failed' ELSE 'pending' END,
                    run_at = now() + (%s * interval '1 second'),
                    locked_at = NULL
                WHERE id = %s
                """,
                (delay_seconds, job.id),
            )
