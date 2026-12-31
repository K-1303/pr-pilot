import os
from uuid import uuid4

import psycopg
import pytest

from pr_agent.adapters.postgres.drafts import PostgresDraftStore


def test_draft_lifecycle_persists_telegram_and_github_ids() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL is needed for the Postgres integration test")

    ref = f"test/repo#{uuid4().hex}"
    store = PostgresDraftStore(database_url)
    with psycopg.connect(database_url) as connection:
        connection.execute(
            """
            INSERT INTO pr_state (ref, role, head_sha, state)
            VALUES (%s, 'author', 'sha-1', 'open')
            """,
            (ref,),
        )

    try:
        draft = store.create(ref, "sha-1", "Original", "src/app.py", 8, None)
        assert draft.status == "waiting"
        duplicate = store.create(ref, "sha-1", "Original", "src/app.py", 8, None)
        assert duplicate.id == draft.id
        assert store.get_by_message_id(77) is None
        store.set_message_id(draft.id, 77)
        assert store.get_by_message_id(77) == store.get(draft.id)
        assert store.edit_waiting(draft.id, "Edited")
        edited = store.get(draft.id)
        assert edited is not None and edited.final_body == "Edited"
        posting = store.start_posting(draft.id)
        assert posting is not None and posting.status == "posting"
        assert store.transition(draft.id, "posting", "posted", "github-comment-1")
        posted = store.get(draft.id)
        assert posted is not None
        assert posted.status == "posted"
        assert posted.external_id == "github-comment-1"
    finally:
        with psycopg.connect(database_url) as connection:
            connection.execute("DELETE FROM drafts WHERE pr_ref = %s", (ref,))
            connection.execute("DELETE FROM pr_state WHERE ref = %s", (ref,))
