import argparse
import logging

from pr_agent.adapters.postgres.migrate import migrate
from pr_agent.bootstrap import build_adapters
from pr_agent.config import Config
from pr_agent.services.summary import format_summary

logger = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="pr-agent")
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("migrate")
    subcommands.add_parser("summary")
    args = parser.parse_args()

    config = Config.model_validate({})
    if args.command == "migrate":
        migrate(config.database_url)
        logger.info("Database migrations complete")
        return

    host, messenger = build_adapters(config)
    if args.command == "summary":
        messenger.send(format_summary(host.list_prs()))


if __name__ == "__main__":
    main()
