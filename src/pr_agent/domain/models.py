from dataclasses import dataclass
from typing import Literal

DraftStatus = Literal["waiting", "posting", "posted", "rejected", "stale"]
LessonSource = Literal["seed", "edit", "rejection"]


@dataclass(frozen=True)
class PR:
    ref: str
    role: Literal["author", "reviewer"]
    head_sha: str
    state: str
    ci_status: str | None = None
    last_comment_at: str | None = None


@dataclass(frozen=True)
class PRDetails:
    ref: str
    title: str
    body: str
    author: str
    url: str
    head_sha: str
    head_ref: str
    base_ref: str
    state: str


@dataclass(frozen=True)
class Comment:
    author: str
    body: str
    created_at: str
    id: int | None = None
    path: str | None = None
    line: int | None = None
    in_reply_to_id: int | None = None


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
class RuntimeStatus:
    paused: bool
    pending_jobs: int
    waiting_drafts: int


@dataclass(frozen=True)
class Draft:
    id: int
    pr_ref: str
    head_sha: str
    body: str
    final_body: str | None
    path: str | None
    line: int | None
    reply_to: int | None
    status: DraftStatus
    message_id: int | None = None
    external_id: str | None = None


@dataclass(frozen=True)
class DraftFeedback:
    id: int
    body: str
    final_body: str | None
    path: str | None
    reply_to: int | None
    status: DraftStatus


@dataclass(frozen=True)
class Lesson:
    id: int
    content: str
    source: LessonSource


@dataclass(frozen=True)
class Update:
    update_id: int
    chat_id: int
    text: str
    message_id: int | None = None
    reply_to_message_id: int | None = None
    callback_data: str | None = None
    callback_query_id: str | None = None
