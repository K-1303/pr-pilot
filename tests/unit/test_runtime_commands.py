from decimal import Decimal
from uuid import UUID

from pr_agent.domain.models import PR, RuntimeStatus, Update
from pr_agent.runtime.loop import _handle_control_command


class FakeState:
    def __init__(self) -> None:
        self.paused = False

    def sync(self, prs: list[PR]) -> int:
        return 0

    def telegram_offset(self) -> int:
        return 0

    def set_telegram_offset(self, offset: int) -> None:
        pass

    def last_summary_date(self) -> str | None:
        return None

    def set_last_summary_date(self, date: str) -> None:
        pass

    def is_paused(self) -> bool:
        return self.paused

    def set_paused(self, paused: bool) -> None:
        self.paused = paused

    def runtime_status(self) -> RuntimeStatus:
        return RuntimeStatus(self.paused, pending_jobs=2, waiting_drafts=3)


class FakeMessenger:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def send(self, text: str) -> None:
        self.messages.append(text)

    def send_draft(self, text: str, draft_id: int) -> int:
        return 1

    def finish_draft(self, message_id: int, text: str) -> None:
        pass

    def answer_callback(self, callback_query_id: str, text: str) -> None:
        pass

    def check_chat(self) -> bool:
        return True

    def updates(self, offset: int) -> list[Update]:
        return []


class FakeUsageStore:
    def monthly_spend(self) -> Decimal:
        return Decimal("12.34")

    def record_usage(
        self,
        run_id: UUID,
        model_name: str,
        input_tokens: int,
        output_tokens: int,
        estimated_cost_usd: Decimal,
    ) -> None:
        del run_id, model_name, input_tokens, output_tokens, estimated_cost_usd


def test_pause_and_resume_commands_toggle_persistent_state() -> None:
    state = FakeState()
    messenger = FakeMessenger()

    assert _handle_control_command("/pause@pr_agent_bot", state, messenger)
    assert state.paused
    assert "paused" in messenger.messages[-1]

    assert _handle_control_command("/resume", state, messenger)
    assert not state.paused
    assert "resumed" in messenger.messages[-1]


def test_status_command_reports_queue_and_waiting_draft_counts() -> None:
    state = FakeState()
    state.paused = True
    messenger = FakeMessenger()

    assert _handle_control_command(
        "/status", state, messenger, FakeUsageStore(), Decimal(20)
    )

    expected = (
        "PR agent is paused.\n"
        "Queued jobs: 2.\n"
        "Drafts awaiting approval: 3.\n"
        "Estimated model spend this month: $12.3400 / $20.00 USD."
    )
    assert messenger.messages == [expected]


def test_unrecognized_command_is_not_consumed() -> None:
    assert not _handle_control_command("/status-extra", FakeState(), FakeMessenger())
