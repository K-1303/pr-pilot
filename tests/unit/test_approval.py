from dataclasses import replace

import httpx
import pytest

from pr_agent.domain.models import (
    PR,
    Comment,
    Draft,
    DraftFeedback,
    DraftStatus,
    PRDetails,
    RuntimeStatus,
    Update,
)
from pr_agent.runtime.loop import _read_updates
from pr_agent.services.approval import ApprovalService


class FakeHost:
    def __init__(self, head_sha: str = "sha-1") -> None:
        self.head_sha = head_sha
        self.posts: list[tuple[object, ...]] = []
        self.existing_comment: str | None = None
        self.post_error: httpx.HTTPError | None = None
        self.comments: list[Comment] = []

    def get_pr(self, ref: str) -> PRDetails:
        return PRDetails(ref, "Title", "", "author", "url", self.head_sha, "branch", "main", "open")

    def find_comment_by_marker(self, ref: str, marker: str) -> str | None:
        del ref, marker
        return self.existing_comment

    def post_comment(
        self,
        ref: str,
        body: str,
        head_sha: str,
        path: str | None,
        line: int | None,
        reply_to: int | None,
    ) -> str:
        if self.post_error is not None:
            raise self.post_error
        self.posts.append((ref, body, head_sha, path, line, reply_to))
        return "987"

    def list_prs(self) -> list[PR]:
        return []

    def get_diff(self, ref: str) -> str:
        raise AssertionError(ref)

    def get_comments(self, ref: str) -> list[Comment]:
        del ref
        return self.comments

    def get_viewer_login(self) -> str:
        return "test-user"

    def get_ci_status(self, ref: str) -> str | None:
        raise AssertionError(ref)


class FakeDraftStore:
    def __init__(self, draft: Draft) -> None:
        self.draft = draft

    def get(self, draft_id: int) -> Draft | None:
        return self.draft if draft_id == self.draft.id else None

    def get_by_message_id(self, message_id: int) -> Draft | None:
        return self.draft if message_id == self.draft.message_id else None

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
        return self.draft

    def waiting_without_message(self, pr_ref: str) -> list[Draft]:
        del pr_ref
        return []

    def set_message_id(self, draft_id: int, message_id: int) -> None:
        if draft_id == self.draft.id:
            self.draft = replace(self.draft, message_id=message_id)

    def start_posting(self, draft_id: int) -> Draft | None:
        if draft_id != self.draft.id or self.draft.status not in {"waiting", "posting"}:
            return None
        self.draft = replace(self.draft, status="posting")
        return self.draft

    def transition(
        self,
        draft_id: int,
        from_status: DraftStatus,
        to_status: DraftStatus,
        external_id: str | None = None,
    ) -> bool:
        if draft_id != self.draft.id or self.draft.status != from_status:
            return False
        self.draft = replace(self.draft, status=to_status, external_id=external_id)
        return True

    def edit_waiting(self, draft_id: int, body: str) -> bool:
        if draft_id != self.draft.id or self.draft.status != "waiting":
            return False
        self.draft = replace(self.draft, final_body=body)
        return True

    def feedback_candidates(self) -> list[DraftFeedback]:
        return []

    def mark_feedback_learned(self, draft_id: int) -> None:
        del draft_id


class FakeMessenger:
    def __init__(self) -> None:
        self.messages: list[str] = []
        self.finished: list[tuple[int, str]] = []
        self.callbacks: list[tuple[str, str]] = []
        self.incoming: list[Update] = []
        self.sent_drafts: list[tuple[str, int]] = []
        self.next_message_id = 101

    def send(self, text: str) -> None:
        self.messages.append(text)

    def send_draft(self, text: str, draft_id: int) -> int:
        self.sent_drafts.append((text, draft_id))
        message_id = self.next_message_id
        self.next_message_id += 1
        return message_id

    def finish_draft(self, message_id: int, text: str) -> None:
        self.finished.append((message_id, text))

    def answer_callback(self, callback_query_id: str, text: str) -> None:
        self.callbacks.append((callback_query_id, text))

    def check_chat(self) -> bool:
        return True

    def updates(self, offset: int) -> list[Update]:
        del offset
        return self.incoming


class FakeRuntimeState:
    def __init__(self) -> None:
        self.offset = 0
        self.paused = False

    def telegram_offset(self) -> int:
        return self.offset

    def set_telegram_offset(self, offset: int) -> None:
        self.offset = offset

    def last_summary_date(self) -> str | None:
        return None

    def set_last_summary_date(self, date: str) -> None:
        del date

    def sync(self, prs: list[PR]) -> int:
        del prs
        return 0

    def is_paused(self) -> bool:
        return self.paused

    def set_paused(self, paused: bool) -> None:
        self.paused = paused

    def runtime_status(self) -> RuntimeStatus:
        return RuntimeStatus(self.paused, pending_jobs=0, waiting_drafts=0)


class FakeMemoryRuntime:
    def __init__(self) -> None:
        self.commands: list[str] = []

    def handle_command(self, text: str) -> str | None:
        self.commands.append(text)
        if text == "/memories":
            return "Saved lessons"
        return None

    def prompt_context(self) -> str:
        return ""

    def run_one(self) -> bool:
        return False


def _draft() -> Draft:
    return Draft(
        id=14,
        pr_ref="owner/repo#12",
        head_sha="sha-1",
        body="Please handle this edge case.",
        final_body=None,
        path=None,
        line=None,
        reply_to=None,
        status="waiting",
        message_id=53,
    )


def test_approval_rejects_existing_draft_reply_to_own_comment() -> None:
    host = FakeHost()
    host.comments = [Comment("test-user", "Agent comment", "2027-01-01", 77, "src/main.go", 40)]
    draft = replace(_draft(), reply_to=77)
    store = FakeDraftStore(draft)
    messenger = FakeMessenger()

    ApprovalService(host, store, messenger, 7).handle_update(
        Update(1, 7, "", message_id=53, callback_data="draft:approve:14", callback_query_id="cb")
    )

    assert host.posts == []
    assert store.draft.status == "stale"
    assert messenger.callbacks == [("cb", "Reply target is not eligible; draft marked stale.")]


def test_approval_posts_reply_to_thread_root_when_selected_comment_is_a_reply() -> None:
    host = FakeHost()
    host.comments = [
        Comment("test-user", "Original comment", "2027-01-01", 77, "src/main.go", 40),
        Comment("reviewer", "Reply to original", "2027-01-01", 79, "src/main.go", 40, 77),
    ]
    draft = replace(_draft(), reply_to=79)
    store = FakeDraftStore(draft)
    messenger = FakeMessenger()

    ApprovalService(host, store, messenger, 7).handle_update(
        Update(1, 7, "", message_id=53, callback_data="draft:approve:14", callback_query_id="cb")
    )

    assert store.draft.status == "posted"
    assert host.posts[0][-1] == 77


def test_approval_posts_only_after_approval_and_stamps_idempotency_marker() -> None:
    host = FakeHost()
    store = FakeDraftStore(_draft())
    messenger = FakeMessenger()
    service = ApprovalService(host, store, messenger, allowed_chat_id=7)

    handled = service.handle_update(
        Update(1, 7, "", message_id=53, callback_data="draft:approve:14", callback_query_id="cb")
    )

    assert handled
    assert len(host.posts) == 1
    assert "<!-- pr-agent-draft:14 -->" in str(host.posts[0][1])
    assert store.draft.status == "posted"
    assert store.draft.external_id == "987"
    assert messenger.callbacks == [("cb", "Comment posted.")]
    assert messenger.finished[0][0] == 53


def test_approval_marks_draft_stale_when_pr_head_changed() -> None:
    host = FakeHost(head_sha="new-sha")
    store = FakeDraftStore(_draft())
    messenger = FakeMessenger()

    ApprovalService(host, store, messenger, 7).handle_update(
        Update(1, 7, "", message_id=53, callback_data="draft:approve:14", callback_query_id="cb")
    )

    assert store.draft.status == "stale"
    assert host.posts == []
    assert messenger.callbacks == [("cb", "PR changed; draft marked stale.")]


def test_edit_is_saved_only_for_waiting_draft_reply() -> None:
    host = FakeHost()
    store = FakeDraftStore(_draft())
    messenger = FakeMessenger()

    handled = ApprovalService(host, store, messenger, 7).handle_update(
        Update(2, 7, "Edited draft text", reply_to_message_id=53)
    )

    assert handled
    assert store.draft.final_body == "Edited draft text"
    assert store.draft.message_id == 101
    assert len(messenger.sent_drafts) == 1
    assert "Edited draft text" in messenger.sent_drafts[0][0]
    assert messenger.finished == [
        (53, "Draft #14 was updated. Use the newer approval card.")
    ]


def test_retry_finds_existing_github_marker_without_posting_twice() -> None:
    host = FakeHost()
    host.existing_comment = "already-posted-comment"
    store = FakeDraftStore(replace(_draft(), status="posting"))
    messenger = FakeMessenger()

    ApprovalService(host, store, messenger, 7).handle_update(
        Update(1, 7, "", message_id=53, callback_data="draft:approve:14", callback_query_id="cb")
    )

    assert host.posts == []
    assert store.draft.status == "posted"
    assert store.draft.external_id == "already-posted-comment"


def test_expired_telegram_callback_does_not_interrupt_post_completion() -> None:
    class ExpiredCallbackMessenger(FakeMessenger):
        def answer_callback(self, callback_query_id: str, text: str) -> None:
            del callback_query_id, text
            raise httpx.HTTPError("callback query expired")

        def finish_draft(self, message_id: int, text: str) -> None:
            del message_id, text
            raise httpx.HTTPError("message is not modified")

    host = FakeHost()
    store = FakeDraftStore(_draft())
    messenger = ExpiredCallbackMessenger()

    ApprovalService(host, store, messenger, 7).handle_update(
        Update(1, 7, "", message_id=53, callback_data="draft:approve:14", callback_query_id="cb")
    )

    assert store.draft.status == "posted"
    assert store.draft.external_id == "987"
    assert messenger.finished == []


def test_repeated_approval_does_not_post_again() -> None:
    class ExpiredCallbackMessenger(FakeMessenger):
        def answer_callback(self, callback_query_id: str, text: str) -> None:
            del callback_query_id, text
            raise httpx.HTTPError("callback query expired")

        def finish_draft(self, message_id: int, text: str) -> None:
            del message_id, text
            raise httpx.HTTPError("message is not modified")

    host = FakeHost()
    store = FakeDraftStore(replace(_draft(), status="posted", external_id="987"))
    messenger = ExpiredCallbackMessenger()

    ApprovalService(host, store, messenger, 7).handle_update(
        Update(2, 7, "", message_id=53, callback_data="draft:approve:14", callback_query_id="cb")
    )

    assert host.posts == []
    assert store.draft.status == "posted"


def test_failed_callback_is_consumed_instead_of_replayed(monkeypatch: pytest.MonkeyPatch) -> None:
    host = FakeHost()
    host.post_error = httpx.ConnectError("GitHub denied the request")
    store = FakeDraftStore(_draft())
    messenger = FakeMessenger()
    messenger.incoming = [
        Update(
            8,
            7,
            "",
            message_id=53,
            callback_data="draft:approve:14",
            callback_query_id="expired-query",
        )
    ]

    def fail_callback_answer(callback_id: str, text: str) -> None:
        del callback_id, text
        raise httpx.HTTPError("callback query expired")

    monkeypatch.setattr(messenger, "answer_callback", fail_callback_answer)
    state = FakeRuntimeState()
    approval = ApprovalService(host, store, messenger, allowed_chat_id=7)

    _read_updates(messenger, state, host, 7, approval, FakeMemoryRuntime())

    assert state.offset == 9
    assert store.draft.status == "waiting"


def test_paused_agent_does_not_apply_draft_approval() -> None:
    host = FakeHost()
    store = FakeDraftStore(_draft())
    messenger = FakeMessenger()
    messenger.incoming = [
        Update(
            8,
            7,
            "",
            message_id=53,
            callback_data="draft:approve:14",
            callback_query_id="paused-query",
        )
    ]
    state = FakeRuntimeState()
    state.set_paused(True)

    _read_updates(
        messenger,
        state,
        host,
        7,
        ApprovalService(host, store, messenger, 7),
        FakeMemoryRuntime(),
    )

    assert host.posts == []
    assert store.draft.status == "waiting"
    assert messenger.callbacks == [
        ("paused-query", "PR agent is paused. Resume before deciding this draft.")
    ]
    assert state.offset == 9


def test_memory_commands_are_handled_only_in_the_allowed_chat() -> None:
    host = FakeHost()
    store = FakeDraftStore(_draft())
    messenger = FakeMessenger()
    messenger.incoming = [
        Update(1, 99, "/memories"),
        Update(2, 7, "/memories"),
    ]
    memory = FakeMemoryRuntime()
    state = FakeRuntimeState()

    _read_updates(messenger, state, host, 7, ApprovalService(host, store, messenger, 7), memory)

    assert memory.commands == ["/memories"]
    assert messenger.messages == ["Saved lessons"]
    assert state.offset == 3
