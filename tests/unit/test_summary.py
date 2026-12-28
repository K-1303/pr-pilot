from pr_agent.domain.models import PR
from pr_agent.services.summary import format_summary


def test_format_summary_groups_authored_and_review_prs() -> None:
    prs = [
        PR(ref="owner/repo#12", role="author", head_sha="abc", state="open"),
        PR(ref="owner/repo#15", role="reviewer", head_sha="def", state="open"),
    ]

    text = format_summary(prs)

    assert "Your PRs" in text
    assert "owner/repo#12 (open)" in text
    assert "To review" in text
    assert "owner/repo#15 (open)" in text


def test_format_summary_shows_none_for_empty_group() -> None:
    text = format_summary([])

    assert "Your PRs\nNone" in text
    assert "To review\nNone" in text
