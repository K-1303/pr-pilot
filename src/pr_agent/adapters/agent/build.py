from decimal import Decimal
from pathlib import Path
from typing import Any

import anthropic
import httpx
import openai
import psycopg
from deepagents import (
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    ProviderProfile,
    create_deep_agent,
    register_harness_profile,
    register_provider_profile,
)
from google.genai.errors import APIError as GoogleAPIError
from langchain_core.exceptions import LangChainException
from langgraph.errors import GraphRecursionError

from pr_agent.adapters.agent.spend import EstimatedSpendCallback
from pr_agent.adapters.agent.tools import build_tools
from pr_agent.config import Config
from pr_agent.ports import CodeHost, DraftStore, JobQueue, UsageStore
from pr_agent.services.work import ReviewError

_EXCLUDED_TOOLS = frozenset(
    {
        "delete",
        "edit_file",
        "execute",
        "glob",
        "grep",
        "ls",
        "read_file",
        "task",
        "write_file",
        "write_todos",
    }
)
_PROVIDERS = ("google_genai", "openai", "anthropic")


class DeepAgentReviewer:
    def __init__(
        self,
        agent: Any,
        max_steps: int,
        usage_store: UsageStore | None = None,
        monthly_budget_usd: Decimal = Decimal("20.00"),
        input_cost_per_million_usd: Decimal = Decimal("1.00"),
        output_cost_per_million_usd: Decimal = Decimal("5.00"),
    ) -> None:
        self._agent = agent
        self._recursion_limit = max_steps * 2 + 1
        self._usage_store = usage_store
        self._monthly_budget_usd = monthly_budget_usd
        self._input_cost_per_million_usd = input_cost_per_million_usd
        self._output_cost_per_million_usd = output_cost_per_million_usd

    def run(self, thread_id: str, prompt: str) -> str:
        try:
            invoke_config: dict[str, Any] = {
                "configurable": {"thread_id": thread_id},
                "recursion_limit": self._recursion_limit,
            }
            if self._usage_store is not None:
                invoke_config["callbacks"] = [
                    EstimatedSpendCallback(
                        self._usage_store,
                        self._monthly_budget_usd,
                        self._input_cost_per_million_usd,
                        self._output_cost_per_million_usd,
                    )
                ]
            result = self._agent.invoke(
                {"messages": [{"role": "user", "content": prompt}]},
                config=invoke_config,
            )
        except (
            anthropic.APIError,
            GoogleAPIError,
            GraphRecursionError,
            httpx.HTTPError,
            LangChainException,
            openai.APIError,
            psycopg.Error,
            TimeoutError,
        ) as error:
            raise ReviewError(f"PR review failed: {error}") from error

        messages = result.get("messages", [])
        if not messages:
            raise ReviewError("PR reviewer returned no messages")
        content = messages[-1].content
        if isinstance(content, str):
            report = content.strip()
        elif isinstance(content, list):
            report = "\n".join(
                str(block["text"])
                for block in content
                if isinstance(block, dict) and isinstance(block.get("text"), str)
            ).strip()
        else:
            report = ""
        if not report:
            raise ReviewError("PR reviewer returned no text report")
        return report


def build_reviewer(
    config: Config,
    host: CodeHost,
    queue: JobQueue,
    drafts: DraftStore,
    checkpointer: Any,
    usage_store: UsageStore,
) -> DeepAgentReviewer:
    _restrict_harness()
    if config.model_api_key:
        register_provider_profile(
            config.model,
            ProviderProfile(init_kwargs={"api_key": config.model_api_key}),
        )
    agent = create_deep_agent(
        model=config.model,
        tools=build_tools(host, queue, drafts),
        system_prompt=_review_instructions(),
        subagents=[],
        checkpointer=checkpointer,
    )
    return DeepAgentReviewer(
        agent,
        config.max_steps,
        usage_store,
        config.monthly_model_budget_usd,
        config.model_input_cost_per_million_usd,
        config.model_output_cost_per_million_usd,
    )


def _restrict_harness() -> None:
    profile = HarnessProfile(
        excluded_tools=_EXCLUDED_TOOLS,
        general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
    )
    for provider in _PROVIDERS:
        register_harness_profile(provider, profile)


def _review_instructions() -> str:
    skill = Path(__file__).resolve().parents[4] / "skills/review/SKILL.md"
    _, _, instructions = skill.read_text().split("---", maxsplit=2)
    return instructions.strip()
