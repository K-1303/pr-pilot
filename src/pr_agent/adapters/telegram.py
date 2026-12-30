import httpx

from pr_agent.domain.models import Update


class TelegramAdapter:
    def __init__(self, token: str, chat_id: int) -> None:
        self._chat_id = chat_id
        self._base_url = f"https://api.telegram.org/bot{token}"
        self._client = httpx.Client(timeout=20)

    def send(self, text: str) -> None:
        if not self.check_chat():
            raise PermissionError("Telegram bot is not authorized for this chat")
        response = self._client.post(
            f"{self._base_url}/sendMessage",
            json={"chat_id": self._chat_id, "text": text},
        )
        response.raise_for_status()

    def check_chat(self) -> bool:
        response = self._client.post(
            f"{self._base_url}/getChat",
            json={"chat_id": self._chat_id},
        )
        if response.status_code != 200:
            return False
        chat = response.json().get("result", {})
        return int(chat.get("id", 0)) == self._chat_id

    def updates(self, offset: int) -> list[Update]:
        response = self._client.post(
            f"{self._base_url}/getUpdates",
            json={"offset": offset, "timeout": 0, "allowed_updates": ["message"]},
        )
        response.raise_for_status()
        updates: list[Update] = []
        for item in response.json().get("result", []):
            message = item.get("message", {})
            chat_id = message.get("chat", {}).get("id")
            text = message.get("text")
            if chat_id is not None:
                updates.append(
                    Update(
                        update_id=int(item["update_id"]),
                        chat_id=int(chat_id),
                        text=str(text or ""),
                    )
                )
        return updates
