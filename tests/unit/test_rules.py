from pr_agent.domain.models import PR, Change
from pr_agent.domain.rules import detect_changes


def test_first_observation_only_queues_opened_change() -> None:
    current = PR(
        ref="owner/repo#12",
        role="author",
        head_sha="abc",
        state="open",
        ci_status="success",
        last_comment_at="2026-12-30T10:00:00Z",
    )

    assert detect_changes(None, current) == [Change(current.ref, "opened", "abc")]


def test_detects_new_commit_comment_ci_and_close_together() -> None:
    previous = PR("owner/repo#12", "author", "old", "open", "pending", None)
    current = PR(
        "owner/repo#12",
        "author",
        "new",
        "closed",
        "failure",
        "2026-12-30T10:00:00Z",
    )

    assert detect_changes(previous, current) == [
        Change(current.ref, "closed", "closed"),
        Change(current.ref, "commits", "new"),
        Change(current.ref, "comment", "2026-12-30T10:00:00Z"),
        Change(current.ref, "ci", "failure"),
    ]
