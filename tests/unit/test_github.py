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

    def get(
        self, path: str, params: dict[str, object], headers: dict[str, str] | None = None
    ) -> FakeResponse:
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
        return FakeResponse([])


def test_list_prs_uses_current_head_and_ci_status() -> None:
    adapter = GitHubAdapter("token", ["owner/repo"])
    adapter._client = FakeClient()  # type: ignore[assignment]

    prs = adapter.list_prs()

    assert prs == [
        PR(ref="owner/repo#12", role="author", head_sha="abc", state="open", ci_status="success")
    ]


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
