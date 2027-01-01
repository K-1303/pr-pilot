from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pr_agent.domain.models import Draft, DraftFeedback, DraftStatus, Job, Update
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


class FakeDraftStore:
    def __init__(self, drafts: list[Draft] | None = None) -> None:
        self.drafts = drafts or []
        self.notified: list[int] = []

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
        raise AssertionError("unused")

    def get(self, draft_id: int) -> Draft | None:
        del draft_id
        return None

    def get_by_message_id(self, message_id: int) -> Draft | None:
        del message_id
        return None

    def waiting_without_message(self, pr_ref: str) -> list[Draft]:
        return [draft for draft in self.drafts if draft.pr_ref == pr_ref]

    def set_message_id(self, draft_id: int, message_id: int) -> None:
        del message_id
        self.notified.append(draft_id)
        self.drafts = [draft for draft in self.drafts if draft.id != draft_id]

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

    def feedback_candidates(self) -> list[DraftFeedback]:
        return []

    def mark_feedback_learned(self, draft_id: int) -> None:
        del draft_id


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

    def send_draft(self, text: str, draft_id: int) -> int:
        del text, draft_id
        return 1

    def finish_draft(self, message_id: int, text: str) -> None:
        del message_id, text

    def answer_callback(self, callback_query_id: str, text: str) -> None:
        del callback_query_id, text

    def check_chat(self) -> bool:
        return True

    def updates(self, offset: int) -> list[Update]:
        del offset
        return []


class FakeMemoryContext:
    def __init__(self, content: str = "") -> None:
        self.content = content

    def prompt_context(self) -> str:
        return self.content


class FakeUsageStore:
    def __init__(self, spend: Decimal) -> None:
        self.spend = spend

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
        del run_id, model_name, input_tokens, output_tokens, estimated_cost_usd


def test_work_reviews_pr_on_its_thread_and_sends_report() -> None:
    job = Job(7, "pr_change", "owner/repo#12", {"kind": "commits", "detail": "abc"}, 0)
    queue = FakeQueue(job)
    reviewer = FakeReviewer("No actionable findings.")
    messenger = FakeMessenger()

    assert WorkService(
        queue, reviewer, messenger, FakeDraftStore(), FakeMemoryContext()
    ).run_one()

    assert reviewer.calls[0][0] == job.thread_id
    assert "commits" in reviewer.calls[0][1]
    assert messenger.messages == ["PR review: owner/repo#12\n\nNo actionable findings."]
    assert queue.completed == [7]
    assert queue.retried == []


def test_budget_limit_leaves_review_job_queued() -> None:
    job = Job(12, "pr_change", "owner/repo#12", {"kind": "opened", "detail": "sha"}, 0)
    queue = FakeQueue(job)
    reviewer = FakeReviewer("Must not run")

    assert not WorkService(
        queue,
        reviewer,
        FakeMessenger(),
        FakeDraftStore(),
        FakeMemoryContext(),
        FakeUsageStore(Decimal(20)),
        Decimal(20),
    ).run_one()

    assert queue.claimed == []
    assert queue.job == job
    assert reviewer.calls == []


def test_comment_event_on_authored_pr_prompts_for_threaded_replies() -> None:
    job = Job(
        10,
        "pr_change",
        "owner/repo#12",
        {"kind": "comment", "detail": "2026-12-31T10:01:00Z", "role": "author"},
        0,
    )

    prompt = WorkService._prompt(job)

    assert "new reply from another user is eligible" in prompt
    assert "even when the thread root was written" in prompt
    assert "new other user's comment ID" in prompt
    assert "propose_comment(reply_to=ID)" in prompt
    assert "Never reply to a new comment authored by the authenticated GitHub account" in prompt
    assert "general conversation comments" in prompt


def test_work_adds_saved_memory_context_to_review_prompt() -> None:
    job = Job(11, "pr_change", "owner/repo#12", {"kind": "opened", "detail": "sha"}, 0)
    reviewer = FakeReviewer("No findings.")
    queue = FakeQueue(job)

    WorkService(
        queue,
        reviewer,
        FakeMessenger(),
        FakeDraftStore(),
        FakeMemoryContext("## Lessons\n- Prefer concise comments."),
    ).run_one()

    assert "Prefer concise comments." in reviewer.calls[0][1]


def test_review_failure_retries_without_sending_a_report() -> None:
    job = Job(8, "pr_change", "owner/repo#12", {"kind": "opened", "detail": "abc"}, 1)
    queue = FakeQueue(job)
    messenger = FakeMessenger()

    assert WorkService(
        queue,
        FakeReviewer(ReviewError("model unavailable")),
        messenger,
        FakeDraftStore(),
        FakeMemoryContext(),
    ).run_one()

    assert messenger.messages == []
    assert queue.retried == [job]
    assert queue.completed == []


def test_work_sends_approval_card_for_agent_proposed_draft() -> None:
    job = Job(9, "pr_change", "owner/repo#12", {"kind": "opened", "detail": "sha"}, 0)
    draft = Draft(
        id=14,
        pr_ref=job.thread_id,
        head_sha="sha",
        body="Please handle this case.",
        final_body=None,
        path="src/app.py",
        line=8,
        reply_to=None,
        status="waiting",
    )
    queue = FakeQueue(job)
    drafts = FakeDraftStore([draft])
    messenger = FakeMessenger()

    assert WorkService(
        queue, FakeReviewer("One finding."), messenger, drafts, FakeMemoryContext()
    ).run_one()

    assert len(messenger.messages) == 1
    assert drafts.notified == [14]
    assert queue.completed == [9]
