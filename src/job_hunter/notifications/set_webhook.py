import argparse
import asyncio

import httpx

from job_hunter.core.config import settings
from job_hunter.notifications.telegram_sender import TelegramAlertSender


async def _run(*, url: str | None, delete: bool, drop_pending_updates: bool) -> None:
    async with httpx.AsyncClient(timeout=10.0) as client:
        sender = TelegramAlertSender(
            client=client,
            bot_token=settings.telegram_bot_token,
            webhook_secret=settings.telegram_webhook_secret,
        )
        if delete:
            await sender.delete_webhook(drop_pending_updates=drop_pending_updates)
            print("Telegram webhook deleted")
        elif url is not None:
            await sender.set_webhook(url, drop_pending_updates=drop_pending_updates)
            print("Telegram webhook registered")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Register or remove the Telegram bot webhook.")
    action_group = parser.add_mutually_exclusive_group(required=True)
    action_group.add_argument("--url", help="Public HTTPS webhook endpoint URL.")
    action_group.add_argument("--delete", action="store_true", help="Remove the active webhook.")
    parser.add_argument(
        "--drop-pending-updates",
        action="store_true",
        help="Drop pending queued Telegram updates.",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    asyncio.run(
        _run(
            url=args.url,
            delete=args.delete,
            drop_pending_updates=args.drop_pending_updates,
        )
    )


if __name__ == "__main__":
    main()
