from __future__ import annotations

import argparse
import logging
import time
from datetime import date, datetime, time as clock_time, timedelta
from zoneinfo import ZoneInfo

from app.client import MaxClient
from app.config import Settings, load_settings
from app.report import build_portfolio_snapshot, format_daily_report
from app.telegram import TelegramClient


LOGGER = logging.getLogger("max_daily_report")


def main() -> None:
    parser = argparse.ArgumentParser(description="MAX daily Telegram fund report")
    parser.add_argument(
        "--once",
        action="store_true",
        help="send one report immediately and exit",
    )
    parser.add_argument(
        "--preview",
        action="store_true",
        help="print one report without sending it to Telegram",
    )
    args = parser.parse_args()

    configure_logging()
    settings = load_settings()
    if args.preview:
        print(create_report(settings))
        return
    if args.once:
        send_report(settings)
        return
    run_forever(settings)


def run_forever(settings: Settings) -> None:
    timezone = ZoneInfo(settings.daily_report_timezone)
    LOGGER.info(
        "Starting daily report scheduler for %s at %s",
        settings.daily_report_timezone,
        settings.daily_report_time.strftime("%H:%M"),
    )

    while True:
        now = datetime.now(timezone)
        scheduled_at = next_report_at(now, settings.daily_report_time)
        wait_seconds = max(0.0, (scheduled_at - now).total_seconds())
        LOGGER.info("Next daily report is scheduled for %s", scheduled_at.isoformat())
        time.sleep(wait_seconds)
        send_report_with_retries(settings)


def send_report_with_retries(settings: Settings) -> None:
    for attempt in range(1, settings.daily_report_max_attempts + 1):
        try:
            send_report(settings)
            return
        except Exception:
            LOGGER.exception(
                "Daily report attempt %s/%s failed",
                attempt,
                settings.daily_report_max_attempts,
            )
            if attempt < settings.daily_report_max_attempts:
                time.sleep(settings.daily_report_retry_minutes * 60)


def create_report(settings: Settings) -> str:
    timezone = ZoneInfo(settings.daily_report_timezone)
    client = MaxClient(settings)
    snapshot = build_portfolio_snapshot(
        client=client,
        quote_currency=settings.report_quote_currency,
        created_at=datetime.now(timezone),
    )
    return format_daily_report(snapshot)


def send_report(settings: Settings) -> None:
    report = create_report(settings)
    telegram = TelegramClient(
        bot_token=settings.telegram_bot_token,
        chat_id=settings.telegram_chat_id,
        timeout_seconds=settings.request_timeout_seconds,
    )
    telegram.send_message(report)
    LOGGER.info("Daily Telegram report sent successfully")


def next_report_at(now: datetime, report_time: clock_time) -> datetime:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")

    scheduled = datetime.combine(
        date=now.date(),
        time=report_time,
        tzinfo=now.tzinfo,
    )
    if scheduled <= now:
        scheduled += timedelta(days=1)
    return scheduled


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


if __name__ == "__main__":
    main()
