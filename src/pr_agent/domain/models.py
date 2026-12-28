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
class Update:
    chat_id: int
    text: str
