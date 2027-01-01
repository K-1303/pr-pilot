import os
from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest

from pr_agent.adapters.postgres.migrate import migrate
from pr_agent.adapters.postgres.usage import PostgresUsageStore


def test_postgres_usage_is_idempotent_and_summed_monthly() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL is needed for the Postgres integration test")

    migrate(database_url)
    store = PostgresUsageStore(database_url)
    run_id = uuid4()
    cost = Decimal("0.00035")
    before = store.monthly_spend()

    try:
        store.record_usage(run_id, "test-model", 100, 50, cost)
        store.record_usage(run_id, "test-model", 100, 50, cost)

        assert store.monthly_spend() >= before + cost
        with psycopg.connect(database_url) as connection:
            row = connection.execute(
                "SELECT count(*) FROM model_usage WHERE run_id = %s",
                (run_id,),
            ).fetchone()
        assert row == (1,)
    finally:
        with psycopg.connect(database_url) as connection:
            connection.execute("DELETE FROM model_usage WHERE run_id = %s", (run_id,))
