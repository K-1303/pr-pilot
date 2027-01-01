import logging
import time
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import psycopg

from pr_agent.config import Config
from pr_agent.ports import (
    CodeHost,
    DraftStore,
    JobQueue,
    MemoryRuntime,
    Messenger,
    Reviewer,
    RuntimeStore,
    UsageStore,
)
from pr_agent.services.approval import ApprovalService
from pr_agent.services.poll import PollService
from pr_agent.services.summary import format_summary
from pr_agent.services.work import WorkService

logger = logging.getLogger(__name__)


def run_loop(
    config: Config,
    host: CodeHost,
    messenger: Messenger,
    state: RuntimeStore,
    queue: JobQueue,
    drafts: DraftStore,
    memory: MemoryRuntime,
    reviewer: Reviewer,
    usage_store: UsageStore,
) -> None:
    poller = PollService(host, state)
    worker = WorkService(
        queue,
        reviewer,
        messenger,
        drafts,
        memory,
        usage_store,
        config.monthly_model_budget_usd,
    )
    approval = ApprovalService(host, drafts, messenger, config.telegram_chat_id)
    zone = ZoneInfo(config.timezone)
    summary_hour, summary_minute = map(int, config.summary_time.split(":"))
    queue.reset_stuck()
    next_poll = 0.0

    while True:
        now = datetime.now(zone)
        try:
            _read_updates(
                messenger,
                state,
                host,
                config.telegram_chat_id,
                approval,
                memory,
                usage_store,
                config.monthly_model_budget_usd,
            )
        except (httpx.HTTPError, psycopg.Error, PermissionError):
            logger.exception("Telegram update handling failed")

        try:
            paused = state.is_paused()
        except psycopg.Error:
            logger.exception("Could not read pause state")
            time.sleep(1)
            continue
        if not paused and time.monotonic() >= next_poll:
            try:
                count = poller.poll()
                logger.info("PR poll complete; queued %d jobs", count)
            except (httpx.HTTPError, psycopg.Error):
                logger.exception("PR poll failed")
            next_poll = time.monotonic() + config.poll_seconds

        if not paused and (now.hour, now.minute) >= (summary_hour, summary_minute):
            date = now.date().isoformat()
            try:
                if state.last_summary_date() != date:
                    queue.enqueue("summary", "daily", {"date": date}, f"summary:{date}")
                    queue.enqueue("learn", "memory", {"date": date}, f"learn:{date}")
                    state.set_last_summary_date(date)
            except psycopg.Error:
                logger.exception("Could not schedule daily summary")

        if not paused:
            try:
                _send_one_summary(queue, messenger, host)
            except psycopg.Error:
                logger.exception("Daily summary job failed")

            try:
                memory.run_one()
            except psycopg.Error:
                logger.exception("Could not process memory learning job")

            try:
                worker.run_one()
            except psycopg.Error:
                logger.exception("Could not process PR review job")
        time.sleep(1)


def _read_updates(
    messenger: Messenger,
    state: RuntimeStore,
    host: CodeHost,
    allowed_chat_id: int,
    approval: ApprovalService,
    memory: MemoryRuntime,
    usage_store: UsageStore | None = None,
    monthly_budget_usd: Decimal | None = None,
) -> None:
    offset = state.telegram_offset()
    for update in messenger.updates(offset):
        if update.chat_id == allowed_chat_id and _handle_control_command(
            update.text, state, messenger, usage_store, monthly_budget_usd
        ):
            offset = update.update_id + 1
            state.set_telegram_offset(offset)
            continue
        try:
            if (
                update.chat_id == allowed_chat_id
                and update.callback_data is not None
                and state.is_paused()
            ):
                if update.callback_query_id is not None:
                    messenger.answer_callback(
                        update.callback_query_id,
                        "PR agent is paused. Resume before deciding this draft.",
                    )
                offset = update.update_id + 1
                state.set_telegram_offset(offset)
                continue
            if approval.handle_update(update):
                offset = update.update_id + 1
                state.set_telegram_offset(offset)
                continue
        except (httpx.HTTPError, psycopg.Error, PermissionError):
            offset = update.update_id + 1
            state.set_telegram_offset(offset)
            raise
        if update.chat_id == allowed_chat_id:
            response = memory.handle_command(update.text)
            if response is not None:
                messenger.send(response)
                offset = update.update_id + 1
                state.set_telegram_offset(offset)
                continue
        words = update.text.strip().split(maxsplit=1)
        if (
            update.chat_id == allowed_chat_id
            and words
            and words[0].split("@")[0] == "/summary"
        ):
            messenger.send(format_summary(host.list_prs()))
        offset = update.update_id + 1
        state.set_telegram_offset(offset)


def _handle_control_command(
    text: str,
    state: RuntimeStore,
    messenger: Messenger,
    usage_store: UsageStore | None = None,
    monthly_budget_usd: Decimal | None = None,
) -> bool:
    words = text.strip().split(maxsplit=1)
    if not words:
        return False
    command = words[0].split("@")[0]
    if command == "/pause":
        state.set_paused(True)
        logger.info("PR agent paused by Telegram command")
        messenger.send("PR agent paused. Send /resume to restart background work.")
    elif command == "/resume":
        state.set_paused(False)
        logger.info("PR agent resumed by Telegram command")
        messenger.send("PR agent resumed.")
    elif command == "/status":
        status = state.runtime_status()
        mode = "paused" if status.paused else "running"
        message = (
            f"PR agent is {mode}.\n"
            f"Queued jobs: {status.pending_jobs}.\n"
            f"Drafts awaiting approval: {status.waiting_drafts}."
        )
        if usage_store is not None and monthly_budget_usd is not None:
            spend = usage_store.monthly_spend()
            message += (
                f"\nEstimated model spend this month: ${spend:.4f} / "
                f"${monthly_budget_usd:.2f} USD."
            )
        messenger.send(message)
    else:
        return False
    return True


def _send_one_summary(queue: JobQueue, messenger: Messenger, host: CodeHost) -> None:
    job = queue.claim(kind="summary")
    if job is None:
        return
    try:
        messenger.send(format_summary(host.list_prs()))
    except (httpx.HTTPError, PermissionError):
        logger.exception("Daily summary failed")
        queue.retry(job)
    else:
        queue.complete(job.id)
