import os
from uuid import uuid4

import psycopg
import pytest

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

        job = queue.claim(kind="pr_change")
        assert job is not None
        for attempt in range(1, 4):
            assert job.attempts == attempt
            queue.retry(job)
            if attempt < 3:
                with psycopg.connect(database_url) as connection:
                    connection.execute(
                        "UPDATE jobs SET run_at = now() WHERE id = %s",
                        (job.id,),
                    )
                job = queue.claim(kind="pr_change")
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
    finally:
        with psycopg.connect(database_url) as connection:
            connection.execute("DELETE FROM jobs WHERE thread_id = %s", (ref,))
            connection.execute("DELETE FROM pr_state WHERE ref = %s", (ref,))
