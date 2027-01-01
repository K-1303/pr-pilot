import logging
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

from pr_agent.ports import UsageStore

logger = logging.getLogger(__name__)


class EstimatedSpendCallback(BaseCallbackHandler):
    raise_error = True

    def __init__(
        self,
        store: UsageStore,
        monthly_budget_usd: Decimal,
        input_cost_per_million_usd: Decimal,
        output_cost_per_million_usd: Decimal,
    ) -> None:
        self._store = store
        self._monthly_budget_usd = monthly_budget_usd
        self._input_cost_per_million_usd = input_cost_per_million_usd
        self._output_cost_per_million_usd = output_cost_per_million_usd

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        run_id = self._run_id(kwargs)
        model_name, input_tokens, output_tokens = self._usage(response)
        if model_name is None:
            self._record_unknown_usage(run_id)
            return
        estimated_cost = (
            Decimal(input_tokens) * self._input_cost_per_million_usd
            + Decimal(output_tokens) * self._output_cost_per_million_usd
        ) / Decimal(1_000_000)
        self._store.record_usage(run_id, model_name, input_tokens, output_tokens, estimated_cost)

    def on_llm_error(self, error: BaseException, **kwargs: Any) -> None:
        del error
        self._record_unknown_usage(self._run_id(kwargs))

    def _record_unknown_usage(self, run_id: UUID) -> None:
        logger.warning("Model usage unavailable; saturating monthly spend estimate")
        self._store.record_usage(
            run_id,
            "unknown",
            0,
            0,
            self._monthly_budget_usd,
        )

    @staticmethod
    def _run_id(kwargs: dict[str, Any]) -> UUID:
        run_id = kwargs.get("run_id")
        return run_id if isinstance(run_id, UUID) else uuid4()

    @staticmethod
    def _usage(response: LLMResult) -> tuple[str | None, int, int]:
        if not response.generations or not response.generations[0]:
            return None, 0, 0
        message = getattr(response.generations[0][0], "message", None)
        usage = getattr(message, "usage_metadata", None)
        metadata = getattr(message, "response_metadata", None)
        if not isinstance(usage, dict) or not isinstance(metadata, dict):
            return None, 0, 0
        model_name = metadata.get("model_name")
        input_tokens = usage.get("input_tokens")
        output_tokens = usage.get("output_tokens")
        if (
            not isinstance(model_name, str)
            or not model_name
            or not isinstance(input_tokens, int)
            or isinstance(input_tokens, bool)
            or input_tokens < 0
            or not isinstance(output_tokens, int)
            or isinstance(output_tokens, bool)
            or output_tokens < 0
        ):
            return None, 0, 0
        return model_name, input_tokens, output_tokens
