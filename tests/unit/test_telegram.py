from typing import Any

import httpx
import pytest

from pr_agent.adapters.telegram import TelegramAdapter, TelegramAPIError


class FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload
        self.status_code = 200

    def json(self) -> dict[str, Any]:
        return self._payload

    def raise_for_status(self) -> None:
        return None


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []

    def post(self, url: str, json: dict[str, object]) -> FakeResponse:
        self.calls.append((url, json))
        if url.endswith("/getChat"):
            return FakeResponse({"ok": True, "result": {"id": 7}})
        if url.endswith("/getUpdates"):
            return FakeResponse(
                {
                    "ok": True,
                    "result": [
                        {
                            "update_id": 1,
                            "message": {
                                "message_id": 11,
                                "chat": {"id": 7},
                                "text": "edited text",
                                "reply_to_message": {"message_id": 9},
                            },
                        },
                        {
                            "update_id": 2,
                            "callback_query": {
                                "id": "cb-2",
                                "data": "draft:approve:4",
                                "message": {"message_id": 9, "chat": {"id": 7}},
                            },
                        },
                    ],
                }
            )
        return FakeResponse({"ok": True, "result": {"message_id": 42}})


class FailingClient:
    def post(self, url: str, json: dict[str, object]) -> FakeResponse:
        request = httpx.Request("POST", url)
        response = httpx.Response(400, request=request)
        raise httpx.HTTPStatusError("Bad Request", request=request, response=response)


def test_updates_parse_draft_replies_and_inline_button_callbacks() -> None:
    adapter = TelegramAdapter("test-token", 7)
    adapter._client = FakeClient()  # type: ignore[assignment]

    updates = adapter.updates(0)

    assert updates[0].reply_to_message_id == 9
    assert updates[0].text == "edited text"
    assert updates[1].callback_query_id == "cb-2"
    assert updates[1].callback_data == "draft:approve:4"
    assert updates[1].message_id == 9


def test_draft_message_has_approval_buttons() -> None:
    adapter = TelegramAdapter("test-token", 7)
    client = FakeClient()
    adapter._client = client  # type: ignore[assignment]

    assert adapter.send_draft("Draft text", 4) == 42

    send_payload = next(payload for url, payload in client.calls if url.endswith("/sendMessage"))
    assert send_payload["reply_markup"] == {
        "inline_keyboard": [
            [
                {"text": "Approve", "callback_data": "draft:approve:4"},
                {"text": "Reject", "callback_data": "draft:reject:4"},
            ]
        ]
    }


def test_telegram_http_errors_do_not_include_bot_token() -> None:
    token = "test-secret-token"
    adapter = TelegramAdapter(token, 7)
    adapter._client = FailingClient()  # type: ignore[assignment]

    with pytest.raises(TelegramAPIError) as error:
        adapter.answer_callback("query", "Approval failed")

    assert token not in str(error.value)
