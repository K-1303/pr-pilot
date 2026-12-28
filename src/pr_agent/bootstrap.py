from pr_agent.adapters.github import GitHubAdapter
from pr_agent.adapters.telegram import TelegramAdapter
from pr_agent.config import Config
from pr_agent.ports import CodeHost, Messenger


def build_adapters(config: Config) -> tuple[CodeHost, Messenger]:
    host = GitHubAdapter(config.github_token, config.repositories)
    messenger = TelegramAdapter(config.telegram_token, config.telegram_chat_id)
    return host, messenger
