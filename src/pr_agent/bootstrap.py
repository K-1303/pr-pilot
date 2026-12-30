from pr_agent.adapters.github import GitHubAdapter
from pr_agent.adapters.postgres.jobs import PostgresJobQueue
from pr_agent.adapters.postgres.state import PostgresPRState
from pr_agent.adapters.telegram import TelegramAdapter
from pr_agent.config import Config
from pr_agent.ports import CodeHost, Messenger
from pr_agent.runtime.loop import run_loop
from pr_agent.services.poll import PollService


def build_adapters(config: Config) -> tuple[CodeHost, Messenger]:
    host = GitHubAdapter(config.github_token, config.repositories)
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
    run_loop(config, host, messenger, state, queue)
