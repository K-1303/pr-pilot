from datetime import UTC, datetime

import psycopg
from psycopg.types.json import Jsonb

from pr_agent.domain.models import PR, RuntimeStatus
from pr_agent.domain.rules import detect_changes


class PostgresPRState:
    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    def sync(self, prs: list[PR]) -> int:
        queued = 0
        with psycopg.connect(self._database_url) as connection:
            for pr in prs:
                row = connection.execute(
                    """
                    SELECT role, head_sha, state, ci_status, last_comment_at
                    FROM pr_state WHERE ref = %s FOR UPDATE
                    """,
                    (pr.ref,),
                ).fetchone()
                previous = self._from_row(pr.ref, row) if row else None
                changes = detect_changes(previous, pr)

                connection.execute(
                    """
                    INSERT INTO pr_state (ref, role, head_sha, state, ci_status, last_comment_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (ref) DO UPDATE SET
                      role = EXCLUDED.role,
                      head_sha = EXCLUDED.head_sha,
                      state = EXCLUDED.state,
                      ci_status = EXCLUDED.ci_status,
                      last_comment_at = EXCLUDED.last_comment_at
                    """,
                    (
                        pr.ref,
                        pr.role,
                        pr.head_sha,
                        pr.state,
                        pr.ci_status,
                        self._parse_time(pr.last_comment_at),
                    ),
                )
                for change in changes:
                    result = connection.execute(
                        """
                        INSERT INTO jobs (kind, thread_id, payload, dedupe_key)
                        VALUES ('pr_change', %s, %s, %s)
                        ON CONFLICT (dedupe_key) DO NOTHING
                        """,
                        (
                            pr.ref,
                            Jsonb(
                                {
                                    "kind": change.kind,
                                    "detail": change.detail,
                                    "role": pr.role,
                                }
                            ),
                            f"pr:{change.pr_ref}:{change.kind}:{change.detail}",
                        ),
                    )
                    queued += result.rowcount
        return queued

    def telegram_offset(self) -> int:
        with psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                "SELECT value FROM kv WHERE key = 'telegram_offset'"
            ).fetchone()
        return int(row[0]) if row else 0

    def set_telegram_offset(self, offset: int) -> None:
        self._set_value("telegram_offset", offset)

    def last_summary_date(self) -> str | None:
        with psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                "SELECT value FROM kv WHERE key = 'last_summary_date'"
            ).fetchone()
        return str(row[0]) if row else None

    def set_last_summary_date(self, date: str) -> None:
        self._set_value("last_summary_date", date)

    def is_paused(self) -> bool:
        with psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                "SELECT value = 'true'::jsonb FROM kv WHERE key = 'paused'"
            ).fetchone()
        return bool(row and row[0])

    def set_paused(self, paused: bool) -> None:
        self._set_value("paused", paused)

    def runtime_status(self) -> RuntimeStatus:
        with psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                """
                SELECT
                  COALESCE(
                    (SELECT value = 'true'::jsonb FROM kv WHERE key = 'paused'),
                    false
                  ),
                  (SELECT count(*) FROM jobs WHERE status = 'pending'),
                  (SELECT count(*) FROM drafts WHERE status = 'waiting')
                """
            ).fetchone()
        if row is None:
            raise RuntimeError("Could not read runtime status")
        return RuntimeStatus(
            paused=bool(row[0]),
            pending_jobs=int(row[1]),
            waiting_drafts=int(row[2]),
        )

    def _set_value(self, key: str, value: str | int | bool) -> None:
        with psycopg.connect(self._database_url) as connection:
            connection.execute(
                """
                INSERT INTO kv (key, value) VALUES (%s, %s)
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
                """,
                (key, Jsonb(value)),
            )

    @staticmethod
    def _from_row(ref: str, row: tuple[object, ...]) -> PR:
        role = row[0]
        head_sha = row[1]
        state = row[2]
        ci_status = row[3]
        comment_time = row[4]
        if role not in ("author", "reviewer"):
            raise ValueError(f"Unexpected PR role in database: {role}")
        if not isinstance(head_sha, str) or not isinstance(state, str):
            raise TypeError(f"Invalid PR state stored for {ref}")
        if ci_status is not None and not isinstance(ci_status, str):
            raise TypeError(f"Invalid CI status stored for {ref}")
        if comment_time is not None and not isinstance(comment_time, datetime):
            raise TypeError(f"Invalid comment timestamp stored for {ref}")
        return PR(
            ref=ref,
            role=role,
            head_sha=head_sha,
            state=state,
            ci_status=ci_status,
            last_comment_at=(
                comment_time.astimezone(UTC).isoformat().replace("+00:00", "Z")
                if isinstance(comment_time, datetime)
                else None
            ),
        )

    @staticmethod
    def _parse_time(value: str | None) -> datetime | None:
        if value is None:
            return None
        return datetime.fromisoformat(value)
