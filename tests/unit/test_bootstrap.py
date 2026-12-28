from pr_agent.config import Config


def test_repositories_are_trimmed() -> None:
    config = Config(
        database_url="postgresql://localhost/pr_agent",
        github_token="test",
        repos=" owner/one,owner/two ",
        telegram_token="test",
        telegram_chat_id=123,
    )

    assert config.repositories == ["owner/one", "owner/two"]
