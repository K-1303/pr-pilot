from typing import Any

import httpx

from pr_agent.adapters.github import GitHubAdapter
from pr_agent.domain.models import PR


class FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.headers: dict[str, str] = {}
        self.text = payload if isinstance(payload, str) else ""

    def json(self) -> Any:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            request = httpx.Request("GET", "https://api.github.com")
            response = httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError("GitHub request failed", request=request, response=response)


class FakeClient:
    def __init__(self, forbid_checks: bool = False) -> None:
        self.forbid_checks = forbid_checks
        self.posts: list[tuple[str, dict[str, str | int]]] = []

    def get(
        self, path: str, params: dict[str, object], headers: dict[str, str] | None = None
    ) -> FakeResponse:
        if path == "/user":
            return FakeResponse({"login": "test-user"})
        if path == "/search/issues":
            query = str(params["q"])
            if "author:@me" in query:
                return FakeResponse({"items": [{"number": 12}]})
            return FakeResponse({"items": []})
        if path.endswith("/pulls/12"):
            if headers and headers.get("Accept") == "application/vnd.github.diff":
                return FakeResponse("1234567890")
            return FakeResponse(
                {
                    "head": {"sha": "abc"},
                    "state": "open",
                    "merged_at": None,
                    "user": {"login": "test-user"},
                    "title": "Test PR",
                    "body": "Description",
                    "html_url": "https://github.com/owner/repo/pull/12",
                    "base": {"ref": "main"},
                }
            )
        if path.endswith("/check-runs"):
            if self.forbid_checks:
                return FakeResponse({}, status_code=403)
            return FakeResponse({"check_runs": [{"status": "completed", "conclusion": "success"}]})
        if path.endswith("/status"):
            return FakeResponse({"state": "success", "statuses": []})
        if path.endswith("/issues/12/comments") and params.get("page") == 1:
            return FakeResponse(
                [
                    {
                        "id": 321,
                        "body": "Conversation comment <!-- pr-agent-draft:4 -->",
                        "created_at": "2026-12-31T10:00:00Z",
                    }
                ]
            )
        if path.endswith("/pulls/12/comments") and params.get("page") == 1:
            return FakeResponse(
                [
                    {
                        "id": 456,
                        "body": "Review comment",
                        "created_at": "2026-12-31T10:01:00Z",
                        "path": "src/app.py",
                        "line": 8,
                    },
                    {
                        "id": 457,
                        "body": "Thread reply",
                        "created_at": "2026-12-31T10:02:00Z",
                        "path": "src/app.py",
                        "line": 8,
                        "in_reply_to_id": 456,
                    },
                ]
            )
        if "comments" in path and params.get("page") == 1:
            return FakeResponse([{"id": 321, "body": "<!-- pr-agent-draft:4 -->"}])
        return FakeResponse([])

    def post(self, path: str, json: dict[str, str | int]) -> FakeResponse:
        self.posts.append((path, json))
        return FakeResponse({"id": 987})


def test_list_prs_uses_current_head_and_ci_status() -> None:
    adapter = GitHubAdapter("token", ["owner/repo"])
    adapter._client = FakeClient()  # type: ignore[assignment]

    prs = adapter.list_prs()

    assert prs == [
        PR(ref="owner/repo#12", role="author", head_sha="abc", state="open", ci_status="success")
    ]


def test_get_viewer_login_reads_authenticated_account() -> None:
    adapter = GitHubAdapter("token", ["owner/repo"])
    adapter._client = FakeClient()  # type: ignore[assignment]

    assert adapter.get_viewer_login() == "test-user"


def test_diff_is_truncated_and_unconfigured_refs_are_rejected() -> None:
    adapter = GitHubAdapter("token", ["owner/repo"], max_diff_chars=5)
    adapter._client = FakeClient()  # type: ignore[assignment]

    assert adapter.get_diff("owner/repo#12") == (
        "12345\n\n[PR diff truncated; 5 characters omitted.]"
    )
    try:
        adapter.get_diff("other/repo#12")
    except ValueError as error:
        assert "not in configured repositories" in str(error)
    else:
        raise AssertionError("unconfigured repository reference should fail")


def test_missing_checks_permission_returns_unknown_ci_without_failing_poll() -> None:
    adapter = GitHubAdapter("token", ["owner/repo"])
    adapter._client = FakeClient(forbid_checks=True)  # type: ignore[assignment]

    assert adapter._get_ci_status("owner/repo", "abc") is None


def test_comments_support_general_inline_and_review_reply_endpoints() -> None:
    adapter = GitHubAdapter("token", ["owner/repo"])
    client = FakeClient()
    adapter._client = client  # type: ignore[assignment]

    assert adapter.post_comment("owner/repo#12", "general", "sha", None, None, None) == "987"
    assert adapter.post_comment("owner/repo#12", "inline", "sha", "src/a.py", 8, None) == "987"
    assert adapter.post_comment("owner/repo#12", "reply", "sha", None, None, 456) == "987"

    assert client.posts == [
        ("/repos/owner/repo/issues/12/comments", {"body": "general"}),
        (
            "/repos/owner/repo/pulls/12/comments",
            {
                "body": "inline",
                "commit_id": "sha",
                "path": "src/a.py",
                "line": 8,
                "side": "RIGHT",
            },
        ),
        ("/repos/owner/repo/pulls/12/comments/456/replies", {"body": "reply"}),
    ]
    assert adapter.find_comment_by_marker("owner/repo#12", "<!-- pr-agent-draft:4 -->") == "321"


def test_comments_include_replyable_review_comment_ids_and_thread_state() -> None:
    adapter = GitHubAdapter("token", ["owner/repo"])
    adapter._client = FakeClient()  # type: ignore[assignment]

    comments = adapter.get_comments("owner/repo#12")

    assert [(comment.id, comment.path, comment.in_reply_to_id) for comment in comments] == [
        (321, None, None),
        (456, "src/app.py", None),
        (457, "src/app.py", 456),
    ]
