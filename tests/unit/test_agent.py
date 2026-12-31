from types import SimpleNamespace
from typing import Any

from pr_agent.adapters.agent.build import DeepAgentReviewer


class FakeAgent:
    def __init__(self) -> None:
        self.config: dict[str, Any] | None = None

    def invoke(self, messages: dict[str, object], config: dict[str, Any]) -> dict[str, object]:
        self.config = config
        assert messages["messages"]
        return {"messages": [SimpleNamespace(content="Review report")]}


def test_reviewer_resumes_pr_thread_and_applies_step_limit() -> None:
    agent = FakeAgent()
    reviewer = DeepAgentReviewer(agent, max_steps=12)

    assert reviewer.run("owner/repo#12", "Review after new commit") == "Review report"
    assert agent.config == {
        "configurable": {"thread_id": "owner/repo#12"},
        "recursion_limit": 25,
    }
