from datetime import datetime

from pr_agent.domain.models import Job, Update
from pr_agent.services.work import ReviewError, WorkService


class FakeQueue:
    def __init__(self, job: Job | None) -> None:
        self.job = job
        self.claimed: list[str] = []
        self.completed: list[int] = []
        self.retried: list[Job] = []

    def claim(self, kind: str | None = None, thread_id: str | None = None) -> Job | None:
        self.claimed.append(kind or "")
        if self.job is not None and self.job.kind == kind and (
            thread_id is None or self.job.thread_id == thread_id
        ):
            job, self.job = self.job, None
            return job
        return None

    def complete(self, job_id: int) -> None:
        self.completed.append(job_id)

    def retry(self, job: Job) -> None:
        self.retried.append(job)

    def enqueue(
        self,
        kind: str,
        thread_id: str,
        payload: dict[str, str],
        dedupe_key: str,
        run_at: datetime | None = None,
    ) -> None:
        del kind, thread_id, payload, dedupe_key, run_at

    def reset_stuck(self) -> None:
        return None


class FakeReviewer:
    def __init__(self, result: str | Exception) -> None:
        self.result = result
        self.calls: list[tuple[str, str]] = []

    def run(self, thread_id: str, prompt: str) -> str:
        self.calls.append((thread_id, prompt))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class FakeMessenger:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def send(self, text: str) -> None:
        self.messages.append(text)

    def check_chat(self) -> bool:
        return True

    def updates(self, offset: int) -> list[Update]:
        del offset
        return []


def test_work_reviews_pr_on_its_thread_and_sends_report() -> None:
    job = Job(7, "pr_change", "owner/repo#12", {"kind": "commits", "detail": "abc"}, 0)
    queue = FakeQueue(job)
    reviewer = FakeReviewer("No actionable findings.")
    messenger = FakeMessenger()

    assert WorkService(queue, reviewer, messenger).run_one()

    assert reviewer.calls[0][0] == job.thread_id
    assert "commits" in reviewer.calls[0][1]
    assert messenger.messages == ["PR review: owner/repo#12\n\nNo actionable findings."]
    assert queue.completed == [7]
    assert queue.retried == []


def test_review_failure_retries_without_sending_a_report() -> None:
    job = Job(8, "pr_change", "owner/repo#12", {"kind": "opened", "detail": "abc"}, 1)
    queue = FakeQueue(job)
    messenger = FakeMessenger()

    assert WorkService(queue, FakeReviewer(ReviewError("model unavailable")), messenger).run_one()

    assert messenger.messages == []
    assert queue.retried == [job]
    assert queue.completed == []
