import logging
import time
from typing import Any, Literal

import httpx

from pr_agent.domain.models import PR, Comment, PRDetails

logger = logging.getLogger(__name__)


class GitHubAdapter:
    def __init__(
        self, token: str, repositories: list[str], max_diff_chars: int = 30000
    ) -> None:
        self._repositories = repositories
        self._max_diff_chars = max_diff_chars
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
            state=self._state(detail),
            ci_status=ci_status,
            last_comment_at=max(comment_times) if comment_times else None,
        )

    def get_pr(self, ref: str) -> PRDetails:
        repo, number = self._parse_ref(ref)
        detail = self._get_json(f"/repos/{repo}/pulls/{number}")
        return PRDetails(
            ref=ref,
            title=str(detail.get("title") or ""),
            body=self._bounded_text(str(detail.get("body") or ""), 8000, "PR description"),
            author=str(detail.get("user", {}).get("login") or ""),
            url=str(detail.get("html_url") or ""),
            head_sha=str(detail["head"]["sha"]),
            head_ref=str(detail["head"].get("ref") or ""),
            base_ref=str(detail["base"].get("ref") or ""),
            state=self._state(detail),
        )

    def get_viewer_login(self) -> str:
        login = self._get_json("/user").get("login")
        if not isinstance(login, str) or not login:
            raise TypeError("GitHub authenticated-user response omitted login")
        return login

    def get_diff(self, ref: str) -> str:
        repo, number = self._parse_ref(ref)
        response = self._request(
            f"/repos/{repo}/pulls/{number}",
            {},
            headers={"Accept": "application/vnd.github.diff"},
        )
        return self._bounded_text(response.text, self._max_diff_chars, "PR diff")

    def get_comments(self, ref: str) -> list[Comment]:
        repo, number = self._parse_ref(ref)
        comments: list[Comment] = []
        for endpoint in (
            f"/repos/{repo}/issues/{number}/comments",
            f"/repos/{repo}/pulls/{number}/comments",
        ):
            items = self._get_json(
                endpoint,
                {"sort": "created", "direction": "desc", "per_page": 100, "page": 1},
            )
            for item in items:
                comments.append(
                    Comment(
                        author=str(item.get("user", {}).get("login") or "unknown"),
                        body=str(item.get("body") or ""),
                        created_at=str(item.get("created_at") or ""),
                        id=int(item["id"]) if item.get("id") is not None else None,
                        path=item.get("path"),
                        line=item.get("line") or item.get("original_line"),
                        in_reply_to_id=(
                            int(item["in_reply_to_id"])
                            if item.get("in_reply_to_id") is not None
                            else None
                        ),
                    )
                )
        return sorted(comments, key=lambda comment: comment.created_at)[-100:]

    def get_ci_status(self, ref: str) -> str | None:
        repo, number = self._parse_ref(ref)
        detail = self._get_json(f"/repos/{repo}/pulls/{number}")
        return self._get_ci_status(repo, str(detail["head"]["sha"]))

    def find_comment_by_marker(self, ref: str, marker: str) -> str | None:
        repo, number = self._parse_ref(ref)
        for endpoint in (
            f"/repos/{repo}/issues/{number}/comments",
            f"/repos/{repo}/pulls/{number}/comments",
        ):
            page = 1
            while True:
                comments = self._get_json(endpoint, {"per_page": 100, "page": page})
                for comment in comments:
                    if marker in str(comment.get("body") or ""):
                        return str(comment["id"])
                if len(comments) < 100:
                    break
                page += 1
        return None

    def post_comment(
        self,
        ref: str,
        body: str,
        head_sha: str,
        path: str | None,
        line: int | None,
        reply_to: int | None,
    ) -> str:
        repo, number = self._parse_ref(ref)
        if reply_to is not None:
            endpoint = f"/repos/{repo}/pulls/{number}/comments/{reply_to}/replies"
            payload: dict[str, str | int] = {"body": body}
        elif path is not None and line is not None:
            endpoint = f"/repos/{repo}/pulls/{number}/comments"
            payload = {
                "body": body,
                "commit_id": head_sha,
                "path": path,
                "line": line,
                "side": "RIGHT",
            }
        else:
            endpoint = f"/repos/{repo}/issues/{number}/comments"
            payload = {"body": body}
        response = self._client.post(endpoint, json=payload)
        response.raise_for_status()
        return str(response.json()["id"])

    def _get_ci_status(self, repo: str, head_sha: str) -> str | None:
        try:
            checks = self._get_json(
                f"/repos/{repo}/commits/{head_sha}/check-runs", {"per_page": 100}
            )["check_runs"]
            status = self._get_json(f"/repos/{repo}/commits/{head_sha}/status")
        except httpx.HTTPStatusError as error:
            if error.response.status_code != 403:
                raise
            logger.warning("GitHub CI checks are not readable for %s@%s", repo, head_sha)
            return None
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

    def _parse_ref(self, ref: str) -> tuple[str, int]:
        repo, separator, number = ref.rpartition("#")
        if not separator or repo not in self._repositories or not number.isdigit():
            raise ValueError(f"PR reference is not in configured repositories: {ref}")
        return repo, int(number)

    @staticmethod
    def _state(detail: dict[str, Any]) -> str:
        return "merged" if detail.get("merged_at") else str(detail["state"])

    @staticmethod
    def _bounded_text(value: str, limit: int, label: str) -> str:
        if len(value) <= limit:
            return value
        omitted = len(value) - limit
        return f"{value[:limit]}\n\n[{label} truncated; {omitted} characters omitted.]"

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

    def _request(
        self,
        path: str,
        params: dict[str, str | int],
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        while True:
            if headers:
                response = self._client.get(path, params=params, headers=headers)
            else:
                response = self._client.get(path, params=params)
            if response.status_code == 403 and response.headers.get("x-ratelimit-remaining") == "0":
                reset = int(response.headers.get("x-ratelimit-reset", "0"))
                time.sleep(max(1, reset - int(time.time())))
                continue
            response.raise_for_status()
            return response
