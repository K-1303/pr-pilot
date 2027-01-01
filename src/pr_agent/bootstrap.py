from pr_agent.adapters.agent.build import build_reviewer
from pr_agent.adapters.github import GitHubAdapter
from pr_agent.adapters.postgres.checkpointer import open_checkpointer
from pr_agent.adapters.postgres.drafts import PostgresDraftStore
from pr_agent.adapters.postgres.jobs import PostgresJobQueue
from pr_agent.adapters.postgres.memories import PostgresMemoryStore
from pr_agent.adapters.postgres.state import PostgresPRState
from pr_agent.adapters.postgres.usage import PostgresUsageStore
from pr_agent.adapters.telegram import TelegramAdapter
from pr_agent.config import Config
from pr_agent.ports import CodeHost, Messenger
from pr_agent.runtime.loop import run_loop
from pr_agent.services.memory import MemoryService
from pr_agent.services.poll import PollService


def build_adapters(config: Config) -> tuple[CodeHost, Messenger]:
    host = GitHubAdapter(config.github_token, config.repositories, config.max_diff_chars)
    messenger = TelegramAdapter(config.telegram_token, config.telegram_chat_id)
    return host, messenger


def poll_once(config: Config) -> int:
    host, _ = build_adapters(config)
    state = PostgresPRState(config.database_url)
    return PollService(host, state).poll()


def run(config: Config) -> None:
    host, messenger = build_adapters(config)
    state = PostgresPRState(config.database_url)
    queue = PostgresJobQueue(config.database_url)
    drafts = PostgresDraftStore(config.database_url)
    memory_store = PostgresMemoryStore(config.database_url)
    usage_store = PostgresUsageStore(config.database_url)
    memory = MemoryService(queue, drafts, memory_store, host)
    with open_checkpointer(config.database_url) as checkpointer:
        reviewer = build_reviewer(config, host, queue, drafts, checkpointer, usage_store)
        run_loop(config, host, messenger, state, queue, drafts, memory, reviewer, usage_store)


def seed_memories(config: Config) -> int:
    host = GitHubAdapter(config.github_token, config.repositories, config.max_diff_chars)
    queue = PostgresJobQueue(config.database_url)
    drafts = PostgresDraftStore(config.database_url)
    memory_store = PostgresMemoryStore(config.database_url)
    memory = MemoryService(queue, drafts, memory_store, host)
    return memory.seed_from_reviews()
