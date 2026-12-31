from datetime import datetime

from pr_agent.adapters.agent.tools import build_tools
from pr_agent.domain.models import PR, Comment, Draft, DraftStatus, Job, PRDetails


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

    def find_comment_by_marker(self, ref: str, marker: str) -> str | None:
        raise AssertionError((ref, marker))

    def post_comment(
        self,
        ref: str,
        body: str,
        head_sha: str,
        path: str | None,
        line: int | None,
        reply_to: int | None,
    ) -> str:
        raise AssertionError((ref, body, head_sha, path, line, reply_to))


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


class FakeDraftStore:
    def create(
        self,
        pr_ref: str,
        head_sha: str,
        body: str,
        path: str | None,
        line: int | None,
        reply_to: int | None,
    ) -> Draft:
        del pr_ref, head_sha, body, path, line, reply_to
        raise AssertionError("tool not invoked")

    def get(self, draft_id: int) -> Draft | None:
        del draft_id
        return None

    def get_by_message_id(self, message_id: int) -> Draft | None:
        del message_id
        return None

    def waiting_without_message(self, pr_ref: str) -> list[Draft]:
        del pr_ref
        return []

    def set_message_id(self, draft_id: int, message_id: int) -> None:
        del draft_id, message_id

    def edit_waiting(self, draft_id: int, body: str) -> bool:
        del draft_id, body
        return False

    def start_posting(self, draft_id: int) -> Draft | None:
        del draft_id
        return None

    def transition(
        self,
        draft_id: int,
        from_status: DraftStatus,
        to_status: DraftStatus,
        external_id: str | None = None,
    ) -> bool:
        del draft_id, from_status, to_status, external_id
        return False


def test_agent_tools_expose_only_review_reads_and_follow_up() -> None:
    tools = build_tools(FakeHost(), FakeQueue(), FakeDraftStore())

    assert [item.name for item in tools] == [
        "get_pr",
        "get_diff",
        "get_comments",
        "get_ci_status",
        "schedule",
        "propose_comment",
    ]
    assert all(not item.args for item in tools[:4])
    assert set(tools[-2].args) == {"delay_minutes", "reason"}
    assert "thread_id" not in tools[-2].args
    assert "runtime" not in tools[-2].args
    assert set(tools[-1].args) == {"body", "path", "line", "reply_to"}
