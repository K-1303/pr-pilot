import psycopg

from pr_agent.domain.models import Draft, DraftFeedback, DraftStatus


class PostgresDraftStore:
    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    def create(
        self,
        pr_ref: str,
        head_sha: str,
        body: str,
        path: str | None,
        line: int | None,
        reply_to: int | None,
    ) -> Draft:
        with psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                """
                INSERT INTO drafts (pr_ref, head_sha, body, path, line, reply_to)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT DO NOTHING
                RETURNING id, pr_ref, head_sha, body, final_body, path, line, reply_to,
                          status, message_id, external_id
                """,
                (pr_ref, head_sha, body, path, line, reply_to),
            ).fetchone()
            if row is None:
                row = connection.execute(
                    self._select()
                    + """
                    WHERE pr_ref = %s AND head_sha = %s AND body = %s
                      AND path IS NOT DISTINCT FROM %s
                      AND line IS NOT DISTINCT FROM %s
                      AND reply_to IS NOT DISTINCT FROM %s
                      AND status IN ('waiting', 'posting', 'posted')
                    ORDER BY id DESC LIMIT 1
                    """,
                    (pr_ref, head_sha, body, path, line, reply_to),
                ).fetchone()
        if row is None:
            raise RuntimeError("Draft insert did not create or find an active draft")
        return self._draft(row)

    def get(self, draft_id: int) -> Draft | None:
        with psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                self._select() + " WHERE id = %s", (draft_id,)
            ).fetchone()
        return self._draft(row) if row else None

    def get_by_message_id(self, message_id: int) -> Draft | None:
        with psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                self._select() + " WHERE message_id = %s", (message_id,)
            ).fetchone()
        return self._draft(row) if row else None

    def waiting_without_message(self, pr_ref: str) -> list[Draft]:
        with psycopg.connect(self._database_url) as connection:
            rows = connection.execute(
                self._select() + " WHERE pr_ref = %s AND status = 'waiting' "
                "AND message_id IS NULL ORDER BY id",
                (pr_ref,),
            ).fetchall()
        return [self._draft(row) for row in rows]

    def set_message_id(self, draft_id: int, message_id: int) -> None:
        with psycopg.connect(self._database_url) as connection:
            connection.execute(
                "UPDATE drafts SET message_id = %s WHERE id = %s AND status = 'waiting'",
                (message_id, draft_id),
            )

    def edit_waiting(self, draft_id: int, body: str) -> bool:
        with psycopg.connect(self._database_url) as connection:
            result = connection.execute(
                """
                UPDATE drafts SET final_body = %s, learned_at = NULL
                WHERE id = %s AND status = 'waiting'
                """,
                (body, draft_id),
            )
        return result.rowcount == 1

    def feedback_candidates(self) -> list[DraftFeedback]:
        with psycopg.connect(self._database_url) as connection:
            rows = connection.execute(
                """
                SELECT id, body, final_body, path, reply_to, status
                FROM drafts
                WHERE learned_at IS NULL
                  AND (
                    status = 'rejected'
                    OR (status = 'posted' AND final_body IS NOT NULL AND final_body <> body)
                  )
                ORDER BY id
                """
            ).fetchall()
        return [self._feedback(row) for row in rows]

    def mark_feedback_learned(self, draft_id: int) -> None:
        with psycopg.connect(self._database_url) as connection:
            connection.execute(
                "UPDATE drafts SET learned_at = now() WHERE id = %s AND learned_at IS NULL",
                (draft_id,),
            )

    def start_posting(self, draft_id: int) -> Draft | None:
        with psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                """
                UPDATE drafts SET status = 'posting', decided_at = now()
                WHERE id = %s AND (
                  status = 'waiting'
                  OR (status = 'posting' AND decided_at < now() - interval '2 minutes')
                )
                RETURNING id, pr_ref, head_sha, body, final_body, path, line, reply_to,
                          status, message_id, external_id
                """,
                (draft_id,),
            ).fetchone()
        return self._draft(row) if row else None

    def transition(
        self,
        draft_id: int,
        from_status: DraftStatus,
        to_status: DraftStatus,
        external_id: str | None = None,
    ) -> bool:
        with psycopg.connect(self._database_url) as connection:
            result = connection.execute(
                """
                UPDATE drafts
                SET status = %s, external_id = COALESCE(%s, external_id),
                    decided_at = CASE WHEN %s IN ('posted', 'rejected', 'stale')
                                      THEN now() ELSE NULL END
                WHERE id = %s AND status = %s
                """,
                (to_status, external_id, to_status, draft_id, from_status),
            )
        return result.rowcount == 1

    @staticmethod
    def _select() -> str:
        return (
            "SELECT id, pr_ref, head_sha, body, final_body, path, line, reply_to, "
            "status, message_id, external_id FROM drafts"
        )

    @staticmethod
    def _draft(row: tuple[object, ...]) -> Draft:
        (
            draft_id,
            pr_ref,
            head_sha,
            body,
            final_body,
            path,
            line,
            reply_to,
            status,
            message_id,
            external_id,
        ) = row
        if (
            not isinstance(draft_id, int)
            or not isinstance(pr_ref, str)
            or not isinstance(head_sha, str)
            or not isinstance(body, str)
            or final_body is not None and not isinstance(final_body, str)
            or path is not None and not isinstance(path, str)
            or line is not None and not isinstance(line, int)
            or reply_to is not None and not isinstance(reply_to, int)
            or status not in {"waiting", "posting", "posted", "rejected", "stale"}
            or message_id is not None and not isinstance(message_id, int)
            or external_id is not None and not isinstance(external_id, str)
        ):
            raise TypeError(f"Invalid draft row: {row!r}")
        if status == "waiting":
            draft_status: DraftStatus = "waiting"
        elif status == "posting":
            draft_status = "posting"
        elif status == "posted":
            draft_status = "posted"
        elif status == "rejected":
            draft_status = "rejected"
        elif status == "stale":
            draft_status = "stale"
        else:
            raise TypeError(f"Invalid draft status: {status!r}")
        return Draft(
            id=draft_id,
            pr_ref=pr_ref,
            head_sha=head_sha,
            body=body,
            final_body=final_body,
            path=path,
            line=line,
            reply_to=reply_to,
            status=draft_status,
            message_id=message_id,
            external_id=external_id,
        )

    @staticmethod
    def _feedback(row: tuple[object, ...]) -> DraftFeedback:
        draft_id, body, final_body, path, reply_to, status = row
        if (
            not isinstance(draft_id, int)
            or not isinstance(body, str)
            or final_body is not None and not isinstance(final_body, str)
            or path is not None and not isinstance(path, str)
            or reply_to is not None and not isinstance(reply_to, int)
            or status not in {"waiting", "posting", "posted", "rejected", "stale"}
        ):
            raise TypeError(f"Invalid draft feedback row: {row!r}")
        if status == "waiting":
            draft_status: DraftStatus = "waiting"
        elif status == "posting":
            draft_status = "posting"
        elif status == "posted":
            draft_status = "posted"
        elif status == "rejected":
            draft_status = "rejected"
        elif status == "stale":
            draft_status = "stale"
        else:
            raise TypeError(f"Invalid draft feedback status: {status!r}")
        return DraftFeedback(
            id=draft_id,
            body=body,
            final_body=final_body,
            path=path,
            reply_to=reply_to,
            status=draft_status,
        )
