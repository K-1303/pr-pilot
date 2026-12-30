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
                    number = int(item["number"])
                    ref = f"{repo}#{number}"
                    if ref not in prs:
                        prs[ref] = self._get_pr(repo, number, ref, role)
        return sorted(prs.values(), key=lambda pr: pr.ref)

    def _get_pr(
        self, repo: str, number: int, ref: str, role: Literal["author", "reviewer"]
    ) -> PR:
        detail = self._get_json(f"/repos/{repo}/pulls/{number}")
        head_sha = detail["head"]["sha"]
        comments = (
            self._get_json(
                f"/repos/{repo}/issues/{number}/comments",
                {"sort": "created", "direction": "desc", "per_page": 1},
            )
            or []
        )
        review_comments = (
            self._get_json(
                f"/repos/{repo}/pulls/{number}/comments",
                {"sort": "created", "direction": "desc", "per_page": 1},
            )
            or []
        )
        comment_times = [
            item["created_at"] for item in [*comments, *review_comments] if item.get("created_at")
        ]
        ci_status = self._get_ci_status(repo, head_sha)
        return PR(
            ref=ref,
            role=role,
            head_sha=head_sha,
            state="merged" if detail.get("merged_at") else detail["state"],
            ci_status=ci_status,
            last_comment_at=max(comment_times) if comment_times else None,
        )

    def _get_ci_status(self, repo: str, head_sha: str) -> str | None:
        checks = self._get_json(
            f"/repos/{repo}/commits/{head_sha}/check-runs", {"per_page": 100}
        )["check_runs"]
        status = self._get_json(f"/repos/{repo}/commits/{head_sha}/status")
        outcomes = [status["state"]] if status.get("statuses") else []
        for check in checks:
            if check["status"] != "completed":
                outcomes.append("pending")
            elif check["conclusion"] in ("success", "neutral", "skipped"):
                outcomes.append("success")
            else:
                outcomes.append("failure")
        if not outcomes:
            return None
        if "failure" in outcomes or "error" in outcomes:
            return "failure"
        if "pending" in outcomes:
            return "pending"
        return "success"

    def _search(self, repo: str, qualifier: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page = 1
        while True:
            response = self._request(
                "/search/issues",
                params={"q": f'repo:{repo} is:pr {qualifier}', "per_page": 100, "page": page},
            )
            data = response.json()
            batch = data["items"]
            items.extend(batch)
            if len(batch) < 100:
                break
            page += 1
        return items

    def _get_json(
        self, path: str, params: dict[str, str | int] | None = None
    ) -> Any:
        response = self._request(path, params or {})
        return response.json()

    def _request(self, path: str, params: dict[str, str | int]) -> httpx.Response:
        while True:
            response = self._client.get(path, params=params)
            if response.status_code == 403 and response.headers.get("x-ratelimit-remaining") == "0":
                reset = int(response.headers.get("x-ratelimit-reset", "0"))
                time.sleep(max(1, reset - int(time.time())))
                continue
            response.raise_for_status()
            return response
