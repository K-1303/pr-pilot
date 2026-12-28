from pr_agent.adapters.github import GitHubAdapter
from pr_agent.domain.models import PR


class FakeResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self._payload = payload
        self.status_code = 200
        self.headers: dict[str, str] = {}

    def json(self) -> dict[str, object]:
        return self._payload

    def raise_for_status(self) -> None:
        return None


class FakeClient:
    def __init__(self) -> None:
        self.calls = 0

    def get(
        self, path: str, params: dict[str, object]
    ) -> FakeResponse:
        del path, params
        self.calls += 1
        if self.calls == 1:
            return FakeResponse(
                {
                    "items": [
                        {"number": 12, "state": "open"},
                    ]
                }
            )
        return FakeResponse({"items": []})


def test_list_prs_deduplicates_and_groups_roles() -> None:
    adapter = GitHubAdapter("token", ["owner/repo"])
    adapter._client = FakeClient()  # type: ignore[assignment]

    prs = adapter.list_prs()

    assert prs == [
        PR(ref="owner/repo#12", role="author", head_sha="", state="open")
    ]
