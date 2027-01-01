import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest

from pr_agent.adapters.postgres.checkpointer import open_checkpointer
from pr_agent.adapters.postgres.jobs import PostgresJobQueue
from pr_agent.adapters.postgres.state import PostgresPRState
from pr_agent.domain.models import PR


def test_poll_persists_dedupes_and_retries_with_a_limit() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL is needed for the Postgres integration test")

    ref = f"test/repo#{uuid4().hex}"
    pr = PR(ref, "author", "sha-1", "open", last_comment_at="2026-12-30T10:00:00Z")
    state = PostgresPRState(database_url)
    queue = PostgresJobQueue(database_url)

    try:
        assert state.sync([pr]) == 1
        assert PostgresPRState(database_url).sync([pr]) == 0

        job = queue.claim(kind="pr_change", thread_id=ref)
        assert job is not None
        assert job.payload["role"] == "author"
        for attempt in range(1, 4):
            assert job.attempts == attempt
            queue.retry(job)
            if attempt < 3:
                with psycopg.connect(database_url) as connection:
                    connection.execute(
                        "UPDATE jobs SET run_at = now() WHERE id = %s",
                        (job.id,),
                    )
                job = queue.claim(kind="pr_change", thread_id=ref)
                assert job is not None

        with psycopg.connect(database_url) as connection:
            row = connection.execute(
                "SELECT status, attempts FROM jobs WHERE thread_id = %s",
                (ref,),
            ).fetchone()
        assert row == ("failed", 3)

        changed = PR(ref, "author", "sha-2", "open")
        assert state.sync([changed]) == 1
        assert state.sync([changed]) == 0

        with open_checkpointer(database_url) as checkpointer:
            assert checkpointer.get_tuple({"configurable": {"thread_id": ref}}) is None

        run_at = datetime.now(UTC) + timedelta(days=1)
        queue.enqueue("follow_up", ref, {"reason": "check CI"}, f"{ref}:follow-up", run_at)
        assert queue.claim(kind="follow_up", thread_id=ref) is None
        with psycopg.connect(database_url) as connection:
            connection.execute(
                "UPDATE jobs SET run_at = now() WHERE dedupe_key = %s",
                (f"{ref}:follow-up",),
            )
        follow_up = queue.claim(kind="follow_up", thread_id=ref)
        assert follow_up is not None
        assert follow_up.thread_id == ref
        assert follow_up.payload == {"reason": "check CI"}
        queue.complete(follow_up.id)
    finally:
        with psycopg.connect(database_url) as connection:
            connection.execute("DELETE FROM jobs WHERE thread_id = %s", (ref,))
            connection.execute("DELETE FROM pr_state WHERE ref = %s", (ref,))
