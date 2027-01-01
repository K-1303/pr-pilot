import logging

import httpx

from pr_agent.domain.models import Draft, Update
from pr_agent.ports import CodeHost, DraftStore, Messenger

MAX_DRAFT_CHARS = 3000
logger = logging.getLogger(__name__)


class ApprovalService:
    def __init__(
        self,
        host: CodeHost,
        drafts: DraftStore,
        messenger: Messenger,
        allowed_chat_id: int,
    ) -> None:
        self._host = host
        self._drafts = drafts
        self._messenger = messenger
        self._allowed_chat_id = allowed_chat_id

    def handle_update(self, update: Update) -> bool:
        if update.chat_id != self._allowed_chat_id:
            return False
        if update.callback_data is not None and update.callback_query_id is not None:
            self._handle_callback(update)
            return True
        if update.reply_to_message_id is not None and update.text.strip():
            return self._edit_draft(update)
        return False

    def _handle_callback(self, update: Update) -> None:
        callback_id = update.callback_query_id
        if callback_id is None:
            return
        data = update.callback_data or ""
        parts = data.split(":")
        if len(parts) != 3 or parts[0] != "draft" or parts[1] not in {"approve", "reject"}:
            self._answer_callback(callback_id, "Unknown action.")
            return
        try:
            draft_id = int(parts[2])
        except ValueError:
            self._answer_callback(callback_id, "Invalid draft.")
            return
        if draft_id < 1 or update.message_id is None:
            self._answer_callback(callback_id, "Invalid draft.", draft_id)
            return

        draft = self._drafts.get(draft_id)
        if draft is None or draft.message_id != update.message_id:
            self._answer_callback(callback_id, "Draft not found.", draft_id)
            return
        if draft.status not in {"waiting", "posting"}:
            self._answer_callback(callback_id, f"Draft is already {draft.status}.", draft.id)
            if draft.message_id is not None:
                self._finish_draft(
                    draft.message_id,
                    f"Draft #{draft.id} is already {draft.status}; no action taken.",
                    draft.id,
                )
            return
        if parts[1] == "reject":
            self._reject(draft, callback_id)
        else:
            self._approve(draft, callback_id)

    def _approve(self, draft: Draft, callback_id: str) -> None:
        try:
            current = self._host.get_pr(draft.pr_ref)
        except httpx.HTTPError:
            logger.exception("Could not verify PR for approved draft %d", draft.id)
            self._answer_callback(
                callback_id,
                "Could not verify the PR; draft is still waiting for approval.",
                draft.id,
            )
            return
        if current.state != "open" or current.head_sha != draft.head_sha:
            self._drafts.transition(draft.id, draft.status, "stale")
            self._answer_callback(callback_id, "PR changed; draft marked stale.", draft.id)
            self._finish_draft(
                draft.message_id or 0,
                f"Draft #{draft.id} is stale; it was not posted because the PR changed.",
                draft.id,
            )
            return

        if draft.reply_to is not None:
            try:
                target = next(
                    (
                        comment
                        for comment in self._host.get_comments(draft.pr_ref)
                        if comment.id == draft.reply_to
                    ),
                    None,
                )
                viewer = self._host.get_viewer_login()
            except httpx.HTTPError:
                logger.exception("Could not verify reply target for draft %d", draft.id)
                self._answer_callback(
                    callback_id,
                    "Could not verify the reply target; draft is still waiting for approval.",
                    draft.id,
                )
                return
            if (
                target is None
                or target.path is None
                or target.author.casefold() == viewer.casefold()
            ):
                self._drafts.transition(draft.id, draft.status, "stale")
                self._answer_callback(
                    callback_id,
                    "Reply target is not eligible; draft marked stale.",
                    draft.id,
                )
                self._finish_draft(
                    draft.message_id or 0,
                    f"Draft #{draft.id} was not posted because its reply target is not eligible.",
                    draft.id,
                )
                return
            reply_to = target.in_reply_to_id or target.id
            if reply_to is None:
                self._drafts.transition(draft.id, draft.status, "stale")
                self._answer_callback(
                    callback_id,
                    "Reply target is not eligible; draft marked stale.",
                    draft.id,
                )
                self._finish_draft(
                    draft.message_id or 0,
                    f"Draft #{draft.id} was not posted because its reply target is not eligible.",
                    draft.id,
                )
                return
        else:
            reply_to = None

        posting = self._drafts.start_posting(draft.id)
        if posting is None:
            latest = self._drafts.get(draft.id)
            status = "still processing" if latest and latest.status == "posting" else (
                latest.status if latest else "unavailable"
            )
            self._answer_callback(callback_id, f"Draft is {status}.", draft.id)
            return

        marker = f"<!-- pr-agent-draft:{draft.id} -->"
        body = (posting.final_body or posting.body).strip()
        marked_body = f"{body}\n\n{marker}"
        try:
            external_id = self._host.find_comment_by_marker(posting.pr_ref, marker)
            if external_id is None:
                external_id = self._host.post_comment(
                    posting.pr_ref,
                    marked_body,
                    posting.head_sha,
                    posting.path,
                    posting.line,
                    reply_to,
                )
        except httpx.HTTPError:
            self._drafts.transition(posting.id, "posting", "waiting")
            logger.exception("Could not publish approved PR draft %d", posting.id)
            self._answer_callback(
                callback_id,
                "GitHub request failed; draft is still waiting for approval.",
                draft.id,
            )
            return

        if not self._drafts.transition(posting.id, "posting", "posted", external_id):
            raise RuntimeError(f"Could not mark draft {posting.id} as posted")
        self._answer_callback(callback_id, "Comment posted.", draft.id)
        if posting.message_id is not None:
            self._finish_draft(
                posting.message_id,
                f"Draft #{posting.id} posted to {posting.pr_ref}.",
                posting.id,
            )

    def _reject(self, draft: Draft, callback_id: str) -> None:
        if not self._drafts.transition(draft.id, "waiting", "rejected"):
            self._answer_callback(callback_id, "Draft is no longer waiting.", draft.id)
            return
        self._answer_callback(callback_id, "Draft rejected.", draft.id)
        if draft.message_id is not None:
            self._finish_draft(
                draft.message_id,
                f"Draft #{draft.id} rejected; it was not posted.",
                draft.id,
            )

    def _answer_callback(
        self, callback_id: str, text: str, draft_id: int | None = None
    ) -> None:
        try:
            self._messenger.answer_callback(callback_id, text)
        except httpx.HTTPError as error:
            logger.warning(
                "Could not acknowledge Telegram callback for draft %s: %s", draft_id, error
            )

    def _finish_draft(self, message_id: int, text: str, draft_id: int) -> None:
        try:
            self._messenger.finish_draft(message_id, text)
        except httpx.HTTPError as error:
            logger.warning("Could not update Telegram draft card %d: %s", draft_id, error)

    def _edit_draft(self, update: Update) -> bool:
        draft = self._drafts.get_by_message_id(update.reply_to_message_id or 0)
        if draft is None:
            return False
        body = update.text.strip()
        if not body or len(body) > MAX_DRAFT_CHARS:
            self._messenger.send(
                f"Draft text must contain 1 to {MAX_DRAFT_CHARS} characters. "
                "Reply to the draft again with the full replacement text."
            )
            return True
        if draft.status != "waiting" or not self._drafts.edit_waiting(draft.id, body):
            self._messenger.send(f"Draft #{draft.id} is no longer editable.")
            return True
        message_id = self._messenger.send_draft(format_draft(draft, body), draft.id)
        self._drafts.set_message_id(draft.id, message_id)
        if draft.message_id is not None:
            self._finish_draft(
                draft.message_id,
                f"Draft #{draft.id} was updated. Use the newer approval card.",
                draft.id,
            )
        return True


def format_draft(draft: Draft, body: str | None = None) -> str:
    target = f"inline at {draft.path}:{draft.line}" if draft.path else (
        f"reply to review comment {draft.reply_to}" if draft.reply_to else "PR conversation"
    )
    content = body if body is not None else (draft.final_body or draft.body)
    return (
        f"Draft #{draft.id} for {draft.pr_ref} ({target})\n\n"
        f"{content}\n\nReply to this message with replacement text to edit."
    )
