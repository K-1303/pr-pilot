from decimal import Decimal

import pytest

from pr_agent.config import Config


def test_repositories_are_trimmed() -> None:
    config = Config(
        database_url="postgresql://localhost/pr_agent",
        github_token="test",
        repos=" owner/one,owner/two ",
        telegram_token="test",
        telegram_chat_id=123,
    )

    assert config.repositories == ["owner/one", "owner/two"]


def test_default_model_budget_and_estimated_token_rates() -> None:
    config = Config(
        database_url="postgresql://localhost/pr_agent",
        github_token="test",
        repos="owner/repo",
        telegram_token="test",
        telegram_chat_id=123,
    )

    assert config.monthly_model_budget_usd == Decimal("20.00")
    assert config.model_input_cost_per_million_usd == Decimal("1.00")
    assert config.model_output_cost_per_million_usd == Decimal("5.00")


@pytest.mark.parametrize(
    "model",
    [
        "google_genai:gemini-model",
        "openai:model",
        "anthropic:model",
    ],
)
def test_config_accepts_each_supported_model_provider(model: str) -> None:
    config = Config(
        database_url="postgresql://localhost/pr_agent",
        github_token="test",
        repos="owner/repo",
        telegram_token="test",
        telegram_chat_id=123,
        model=model,
    )

    assert config.model == model
