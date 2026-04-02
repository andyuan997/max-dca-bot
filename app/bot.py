from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from app.client import MaxApiError, MaxClient
from app.config import Settings, load_settings


LOGGER = logging.getLogger("max_dca_bot")


def run() -> None:
    configure_logging()
    settings = load_settings()
    client = MaxClient(settings)
    LOGGER.info(
        "Starting MAX DCA bot with %s order(s), every %s hour(s), dry_run=%s",
        len(settings.orders),
        settings.interval_hours,
        settings.dry_run,
    )
    run_forever(settings, client)


def run_forever(settings: Settings, client: MaxClient) -> None:
    interval_seconds = settings.interval_hours * 60 * 60
    while True:
        started_at = datetime.now(timezone.utc)
        execute_cycle(settings, client, started_at)
        LOGGER.info("Cycle finished. Sleeping for %s seconds.", interval_seconds)
        time.sleep(interval_seconds)


def execute_cycle(
    settings: Settings,
    client: MaxClient,
    started_at: datetime,
) -> None:
    LOGGER.info("Executing DCA cycle at %s", started_at.isoformat())
    for order in settings.orders:
        if settings.dry_run:
            LOGGER.info(
                "[DRY_RUN] Would place market buy: market=%s volume=%s",
                order.normalized_market,
                order.volume,
            )
            continue

        try:
            response = client.create_market_buy_order(order.market, order.volume)
        except MaxApiError:
            LOGGER.exception(
                "Failed to place market buy order for market=%s volume=%s",
                order.normalized_market,
                order.volume,
            )
            continue

        LOGGER.info(
            "Order submitted successfully: market=%s volume=%s response=%s",
            order.normalized_market,
            order.volume,
            response,
        )


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
