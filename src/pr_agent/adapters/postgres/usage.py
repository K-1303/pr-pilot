from decimal import Decimal
from uuid import UUID

import psycopg


class PostgresUsageStore:
    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    def monthly_spend(self) -> Decimal:
        with psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                """
                SELECT COALESCE(SUM(estimated_cost_usd), 0)
                FROM model_usage
                WHERE recorded_at >= (
                  date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
                )
                """
            ).fetchone()
        if row is None:
            raise RuntimeError("Could not read monthly model usage")
        return Decimal(row[0])

    def record_usage(
        self,
        run_id: UUID,
        model_name: str,
        input_tokens: int,
        output_tokens: int,
        estimated_cost_usd: Decimal,
    ) -> None:
        with psycopg.connect(self._database_url) as connection:
            connection.execute(
                """
                INSERT INTO model_usage
                  (run_id, model_name, input_tokens, output_tokens, estimated_cost_usd)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (run_id) DO NOTHING
                """,
                (run_id, model_name, input_tokens, output_tokens, estimated_cost_usd),
            )
