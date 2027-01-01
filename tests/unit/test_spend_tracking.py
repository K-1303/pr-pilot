from decimal import Decimal
from uuid import UUID

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from pr_agent.adapters.agent.spend import EstimatedSpendCallback


class FakeUsageStore:
    def __init__(self) -> None:
        self.records: list[tuple[UUID, str, int, int, Decimal]] = []
        self.spend = Decimal(0)

    def monthly_spend(self) -> Decimal:
        return self.spend

    def record_usage(
        self,
        run_id: UUID,
        model_name: str,
        input_tokens: int,
        output_tokens: int,
        estimated_cost_usd: Decimal,
    ) -> None:
        self.records.append(
            (run_id, model_name, input_tokens, output_tokens, estimated_cost_usd)
        )
        self.spend += estimated_cost_usd


def _result(
    usage: dict[str, int] | None,
    model_name: str | None = "test-model",
) -> LLMResult:
    metadata = {"model_name": model_name} if model_name is not None else {}
    message = AIMessage(
        content="response",
        usage_metadata=usage,
        response_metadata=metadata,
    )
    return LLMResult(generations=[[ChatGeneration(message=message)]])


def test_usage_callback_records_estimated_cost_per_model_call() -> None:
    store = FakeUsageStore()
    callback = EstimatedSpendCallback(
        store,
        monthly_budget_usd=Decimal(20),
        input_cost_per_million_usd=Decimal(1),
        output_cost_per_million_usd=Decimal(5),
    )
    run_id = UUID("b08f8eab-6e5f-4e88-9fa0-21f837201c1a")

    callback.on_llm_end(
        _result({"input_tokens": 100, "output_tokens": 50, "total_tokens": 150}),
        run_id=run_id,
    )

    assert store.records == [
        (run_id, "test-model", 100, 50, Decimal("0.00035"))
    ]


def test_missing_usage_metadata_saturates_the_monthly_budget() -> None:
    store = FakeUsageStore()
    callback = EstimatedSpendCallback(
        store,
        monthly_budget_usd=Decimal(20),
        input_cost_per_million_usd=Decimal(1),
        output_cost_per_million_usd=Decimal(5),
    )

    callback.on_llm_end(_result(None))

    assert store.records[0][1:] == ("unknown", 0, 0, Decimal(20))


def test_failed_model_call_saturates_the_monthly_budget() -> None:
    store = FakeUsageStore()
    callback = EstimatedSpendCallback(
        store,
        monthly_budget_usd=Decimal(20),
        input_cost_per_million_usd=Decimal(1),
        output_cost_per_million_usd=Decimal(5),
    )
    run_id = UUID("b08f8eab-6e5f-4e88-9fa0-21f837201c1a")

    callback.on_llm_error(RuntimeError("model failure"), run_id=run_id)

    assert store.records == [(run_id, "unknown", 0, 0, Decimal(20))]
