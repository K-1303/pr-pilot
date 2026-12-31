from datetime import datetime

from pr_agent.adapters.agent.tools import build_tools
from pr_agent.domain.models import PR, Comment, Job, PRDetails


class FakeHost:
    def list_prs(self) -> list[PR]:
        return []

    def get_pr(self, ref: str) -> PRDetails:
        raise AssertionError(ref)

    def get_diff(self, ref: str) -> str:
        raise AssertionError(ref)

    def get_comments(self, ref: str) -> list[Comment]:
        raise AssertionError(ref)

    def get_ci_status(self, ref: str) -> str | None:
        raise AssertionError(ref)


class FakeQueue:
    def enqueue(
        self,
        kind: str,
        thread_id: str,
        payload: dict[str, str],
        dedupe_key: str,
        run_at: datetime | None = None,
    ) -> None:
        del kind, thread_id, payload, dedupe_key, run_at

    def claim(self, kind: str | None = None, thread_id: str | None = None) -> Job | None:
        del kind, thread_id
        return None

    def complete(self, job_id: int) -> None:
        del job_id

    def retry(self, job: Job) -> None:
        del job

    def reset_stuck(self) -> None:
        return None


def test_agent_tools_expose_only_review_reads_and_follow_up() -> None:
    tools = build_tools(FakeHost(), FakeQueue())

    assert [item.name for item in tools] == [
        "get_pr",
        "get_diff",
        "get_comments",
        "get_ci_status",
        "schedule",
    ]
    assert all(not item.args for item in tools[:4])
    assert set(tools[-1].args) == {"delay_minutes", "reason"}
    assert "thread_id" not in tools[-1].args
    assert "runtime" not in tools[-1].args
