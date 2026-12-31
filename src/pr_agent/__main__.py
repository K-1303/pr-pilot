import argparse
import logging

from pr_agent.adapters.postgres.migrate import migrate
from pr_agent.bootstrap import build_adapters, poll_once, run
from pr_agent.config import Config, DatabaseConfig
from pr_agent.services.summary import format_summary

logger = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(prog="pr-agent")
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("migrate")
    subcommands.add_parser("summary")
    subcommands.add_parser("poll")
    subcommands.add_parser("run")
    args = parser.parse_args()

    if args.command == "migrate":
        migrate(DatabaseConfig.model_validate({}).database_url)
        logger.info("Database migrations complete")
        return

    config = Config.model_validate({})
    host, messenger = build_adapters(config)
    if args.command == "summary":
        messenger.send(format_summary(host.list_prs()))
    elif args.command == "poll":
        count = poll_once(config)
        logger.info("PR poll complete; queued %d jobs", count)
    elif args.command == "run":
        run(config)


if __name__ == "__main__":
    main()
