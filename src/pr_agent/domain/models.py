from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class PR:
    ref: str
    role: Literal["author", "reviewer"]
    head_sha: str
    state: str
    ci_status: str | None = None
    last_comment_at: str | None = None


@dataclass(frozen=True)
class Change:
    pr_ref: str
    kind: Literal["opened", "commits", "comment", "ci", "closed"]
    detail: str


@dataclass(frozen=True)
class Job:
    id: int
    kind: str
    thread_id: str
    payload: dict[str, str]
    attempts: int


@dataclass(frozen=True)
class Update:
    update_id: int
    chat_id: int
    text: str
