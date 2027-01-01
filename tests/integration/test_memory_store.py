import os
from uuid import uuid4

import psycopg
import pytest

from pr_agent.adapters.postgres.drafts import PostgresDraftStore
from pr_agent.adapters.postgres.memories import PostgresMemoryStore
from pr_agent.adapters.postgres.migrate import migrate


def test_postgres_memory_deduplicates_and_tracks_learned_drafts() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL is needed for the Postgres integration test")

    migrate(database_url)
    ref = f"test/repo#{uuid4().hex}"
    unique_content = f"Memory integration {uuid4().hex}"
    drafts = PostgresDraftStore(database_url)
    memories = PostgresMemoryStore(database_url)

    with psycopg.connect(database_url) as connection:
        connection.execute(
            """
            INSERT INTO pr_state (ref, role, head_sha, state)
            VALUES (%s, 'author', 'sha-1', 'open')
            """,
            (ref,),
        )

    try:
        draft = drafts.create(ref, "sha-1", "Original", "src/app.py", 8, None)
        assert drafts.edit_waiting(draft.id, "Edited")
        assert drafts.start_posting(draft.id) is not None
        assert drafts.transition(draft.id, "posting", "posted")
        candidates = drafts.feedback_candidates()
        assert any(candidate.id == draft.id for candidate in candidates)
        assert memories.add(unique_content, "edit", f"draft:{draft.id}")
        assert not memories.add(unique_content.lower(), "edit", f"draft:{draft.id}")
        assert any(lesson.content == unique_content for lesson in memories.list())

        drafts.mark_feedback_learned(draft.id)
        assert all(candidate.id != draft.id for candidate in drafts.feedback_candidates())
    finally:
        for lesson in memories.list():
            if lesson.content == unique_content:
                memories.remove(lesson.id)
        with psycopg.connect(database_url) as connection:
            connection.execute("DELETE FROM drafts WHERE pr_ref = %s", (ref,))
            connection.execute("DELETE FROM pr_state WHERE ref = %s", (ref,))
