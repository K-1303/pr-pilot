from typing import Any

from pr_agent.adapters.github import GitHubAdapter
from pr_agent.domain.models import PR


class FakeResponse:
    def __init__(self, payload: Any) -> None:
        self._payload = payload
        self.status_code = 200
        self.headers: dict[str, str] = {}

    def json(self) -> Any:
        return self._payload

    def raise_for_status(self) -> None:
        return None


class FakeClient:
    def get(self, path: str, params: dict[str, object]) -> FakeResponse:
        if path == "/search/issues":
            query = str(params["q"])
            if "author:@me" in query:
                return FakeResponse({"items": [{"number": 12}]})
            return FakeResponse({"items": []})
        if path.endswith("/pulls/12"):
            return FakeResponse(
                {
                    "head": {"sha": "abc"},
                    "state": "open",
                    "merged_at": None,
                }
            )
        if path.endswith("/check-runs"):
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
