import time
from typing import Any, Literal

import httpx

from pr_agent.domain.models import PR


class GitHubAdapter:
    def __init__(self, token: str, repositories: list[str]) -> None:
        self._repositories = repositories
        self._client = httpx.Client(
            base_url="https://api.github.com",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            timeout=20,
        )

    def list_prs(self) -> list[PR]:
        prs: dict[str, PR] = {}
        queries: tuple[tuple[str, Literal["author", "reviewer"]], ...] = (
            ("author:@me", "author"),
            ("review-requested:@me", "reviewer"),
            ("reviewed-by:@me", "reviewer"),
        )
        for qualifier, role in queries:
            for repo in self._repositories:
                for item in self._search(repo, qualifier):
                    number = item["number"]
                    ref = f"{repo}#{number}"
                    if ref not in prs:
                        prs[ref] = PR(
                            ref=ref,
                            role=role,
                            head_sha=item.get("head_sha", ""),
                            state=item["state"],
                        )
        return sorted(prs.values(), key=lambda pr: pr.ref)

    def _search(self, repo: str, qualifier: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page = 1
        while True:
            response = self._request(
                "/search/issues",
                params={"q": f'repo:{repo} is:pr {qualifier}', "per_page": 100, "page": page},
            )
            if response.status_code == 403 and response.headers.get("x-ratelimit-remaining") == "0":
                reset = int(response.headers.get("x-ratelimit-reset", "0"))
                time.sleep(max(1, reset - int(time.time())))
                continue
            response.raise_for_status()
            data = response.json()
            batch = data["items"]
            items.extend(batch)
            if len(batch) < 100:
                break
            page += 1
        return items

    def _request(self, path: str, params: dict[str, str | int]) -> httpx.Response:
        return self._client.get(path, params=params)
