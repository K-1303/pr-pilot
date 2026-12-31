import httpx

from pr_agent.domain.models import Update


class TelegramAPIError(httpx.HTTPError):
    pass


class TelegramAdapter:
    def __init__(self, token: str, chat_id: int) -> None:
        self._chat_id = chat_id
        self._base_url = f"https://api.telegram.org/bot{token}"
        self._client = httpx.Client(timeout=20)

    def send(self, text: str) -> None:
        if not self.check_chat():
            raise PermissionError("Telegram bot is not authorized for this chat")
        self._post(
            f"{self._base_url}/sendMessage",
            json={"chat_id": self._chat_id, "text": text},
        )

    def send_draft(self, text: str, draft_id: int) -> int:
        if not self.check_chat():
            raise PermissionError("Telegram bot is not authorized for this chat")
        response = self._post(
            f"{self._base_url}/sendMessage",
            json={
                "chat_id": self._chat_id,
                "text": text,
                "reply_markup": self._keyboard(draft_id),
            },
        )
        result = response.get("result")
        message_id = result.get("message_id") if isinstance(result, dict) else None
        if not isinstance(message_id, int):
            raise TelegramAPIError("Telegram sendMessage response omitted message_id")
        return message_id

    def edit_draft(self, message_id: int, text: str, draft_id: int) -> None:
        self._post(
            f"{self._base_url}/editMessageText",
            json={
                "chat_id": self._chat_id,
                "message_id": message_id,
                "text": text,
                "reply_markup": self._keyboard(draft_id),
            },
        )

    def finish_draft(self, message_id: int, text: str) -> None:
        self._post(
            f"{self._base_url}/editMessageText",
            json={
                "chat_id": self._chat_id,
                "message_id": message_id,
                "text": text,
                "reply_markup": {"inline_keyboard": []},
            },
        )

    def answer_callback(self, callback_query_id: str, text: str) -> None:
        self._post(
            f"{self._base_url}/answerCallbackQuery",
            json={"callback_query_id": callback_query_id, "text": text},
        )

    def check_chat(self) -> bool:
        try:
            response = self._client.post(
                f"{self._base_url}/getChat",
                json={"chat_id": self._chat_id},
            )
        except httpx.HTTPError:
            raise TelegramAPIError("Telegram getChat request failed") from None
        if response.status_code != 200:
            return False
        chat = response.json().get("result", {})
        return int(chat.get("id", 0)) == self._chat_id

    def updates(self, offset: int) -> list[Update]:
        response = self._request(
            f"{self._base_url}/getUpdates",
            {
                "offset": offset,
                "timeout": 0,
                "allowed_updates": ["message", "callback_query"],
            },
        )
        payload = response.json()
        if not isinstance(payload, dict):
            raise TelegramAPIError("Telegram getUpdates returned an invalid response")
        updates: list[Update] = []
        for item in payload.get("result", []):
            callback = item.get("callback_query")
            message = callback.get("message", {}) if callback else item.get("message", {})
            chat_id = message.get("chat", {}).get("id")
            if chat_id is not None:
                updates.append(
                    Update(
                        update_id=int(item["update_id"]),
                        chat_id=int(chat_id),
                        text=str(message.get("text") or ""),
                        message_id=(
                            int(message["message_id"]) if message.get("message_id") else None
                        ),
                        reply_to_message_id=(
                            int(message["reply_to_message"]["message_id"])
                            if message.get("reply_to_message", {}).get("message_id")
                            else None
                        ),
                        callback_data=(
                            str(callback["data"]) if callback and "data" in callback else None
                        ),
                        callback_query_id=(str(callback["id"]) if callback else None),
                    )
                )
        return updates

    def _post(self, endpoint: str, json: dict[str, object]) -> dict[str, object]:
        response = self._request(endpoint, json)
        result = response.json()
        if not isinstance(result, dict):
            raise TelegramAPIError("Telegram returned an invalid API response")
        if not result.get("ok"):
            description = result.get("description", "unknown error")
            raise TelegramAPIError(f"Telegram API request failed: {description}")
        return result

    def _request(
        self, endpoint: str, json: dict[str, object]
    ) -> httpx.Response:
        try:
            response = self._client.post(endpoint, json=json)
            response.raise_for_status()
        except httpx.HTTPError as error:
            status = (
                f" (HTTP {error.response.status_code})"
                if isinstance(error, httpx.HTTPStatusError)
                else ""
            )
            raise TelegramAPIError(f"Telegram request failed{status}") from None
        return response

    def _keyboard(self, draft_id: int) -> dict[str, list[list[dict[str, str]]]]:
        return {
            "inline_keyboard": [
                [
                    {"text": "Approve", "callback_data": f"draft:approve:{draft_id}"},
                    {"text": "Reject", "callback_data": f"draft:reject:{draft_id}"},
                ]
            ]
        }
