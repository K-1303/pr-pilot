import logging
import time
from datetime import datetime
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
) -> None:
    poller = PollService(host, state)
    worker = WorkService(queue, reviewer, messenger, drafts, memory)
    approval = ApprovalService(host, drafts, messenger, config.telegram_chat_id)
    zone = ZoneInfo(config.timezone)
    summary_hour, summary_minute = map(int, config.summary_time.split(":"))
    queue.reset_stuck()
    next_poll = 0.0

    while True:
        now = datetime.now(zone)
        if time.monotonic() >= next_poll:
            try:
                count = poller.poll()
                logger.info("PR poll complete; queued %d jobs", count)
            except (httpx.HTTPError, psycopg.Error):
                logger.exception("PR poll failed")
            next_poll = time.monotonic() + config.poll_seconds

        try:
            _read_updates(messenger, state, host, config.telegram_chat_id, approval, memory)
        except (httpx.HTTPError, psycopg.Error, PermissionError):
            logger.exception("Telegram update handling failed")

        if (now.hour, now.minute) >= (summary_hour, summary_minute):
            date = now.date().isoformat()
            try:
                if state.last_summary_date() != date:
                    queue.enqueue("summary", "daily", {"date": date}, f"summary:{date}")
                    queue.enqueue("learn", "memory", {"date": date}, f"learn:{date}")
                    state.set_last_summary_date(date)
            except psycopg.Error:
                logger.exception("Could not schedule daily summary")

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
) -> None:
    offset = state.telegram_offset()
    for update in messenger.updates(offset):
        try:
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
