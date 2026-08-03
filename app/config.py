from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, time as clock_time
from decimal import Decimal, InvalidOperation
from typing import List
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv


DEFAULT_BASE_URL = "https://max-api.maicoin.com"
DEFAULT_ORDER_PATH = "/api/v2/orders"
DEFAULT_DAILY_REPORT_TIME = clock_time(hour=9)
DEFAULT_DAILY_REPORT_TIMEZONE = "Asia/Taipei"
DEFAULT_REPORT_QUOTE_CURRENCY = "twd"
STRIP_CHARS = " \t\r\n\"'`“”‘’「」『』（）()[]{}<>"


@dataclass(frozen=True)
class OrderConfig:
    market: str
    volume: Decimal

    @property
    def normalized_market(self) -> str:
        return self.market.replace("/", "").lower()


@dataclass(frozen=True)
class Settings:
    access_key: str
    secret_key: str
    interval_hours: int
    orders: List[OrderConfig]
    base_url: str = DEFAULT_BASE_URL
    order_path: str = DEFAULT_ORDER_PATH
    dry_run: bool = True
    request_timeout_seconds: int = 15
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    daily_report_time: clock_time = DEFAULT_DAILY_REPORT_TIME
    daily_report_timezone: str = DEFAULT_DAILY_REPORT_TIMEZONE
    report_quote_currency: str = DEFAULT_REPORT_QUOTE_CURRENCY
    daily_report_max_attempts: int = 3
    daily_report_retry_minutes: int = 5
    order_confirm_timeout_seconds: int = 30
    order_confirm_poll_seconds: int = 1
    post_trade_report_delay_seconds: int = 2


def load_settings() -> Settings:
    load_dotenv()
    access_key = required_env("MAX_ACCESS_KEY")
    secret_key = required_env("MAX_SECRET_KEY")
    # Kept for backward-compatible settings loading. The bot now runs once per
    # day at DAILY_REPORT_TIME instead of using this interval.
    interval_hours = positive_int_env("DCA_INTERVAL_HOURS", default=24)
    orders = parse_orders(required_env("DCA_ORDERS"))
    base_url = sanitize_base_url(os.getenv("MAX_BASE_URL", DEFAULT_BASE_URL))
    order_path = sanitize_order_path(os.getenv("MAX_ORDER_PATH", DEFAULT_ORDER_PATH))
    dry_run = bool_env("DRY_RUN", default=True)
    request_timeout_seconds = positive_int_env(
        "REQUEST_TIMEOUT_SECONDS",
        default=15,
    )
    daily_report_time = time_env(
        "DAILY_REPORT_TIME",
        default=DEFAULT_DAILY_REPORT_TIME,
    )
    daily_report_timezone = timezone_env(
        "DAILY_REPORT_TIMEZONE",
        default=DEFAULT_DAILY_REPORT_TIMEZONE,
    )
    return Settings(
        access_key=access_key,
        secret_key=secret_key,
        interval_hours=interval_hours,
        orders=orders,
        base_url=base_url,
        order_path=order_path,
        dry_run=dry_run,
        request_timeout_seconds=request_timeout_seconds,
        telegram_bot_token=optional_env("TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=optional_env("TELEGRAM_CHAT_ID"),
        daily_report_time=daily_report_time,
        daily_report_timezone=daily_report_timezone,
        report_quote_currency=normalize_currency(
            os.getenv("REPORT_QUOTE_CURRENCY", DEFAULT_REPORT_QUOTE_CURRENCY)
        ),
        daily_report_max_attempts=positive_int_env(
            "DAILY_REPORT_MAX_ATTEMPTS",
            default=3,
        ),
        daily_report_retry_minutes=positive_int_env(
            "DAILY_REPORT_RETRY_MINUTES",
            default=5,
        ),
        order_confirm_timeout_seconds=positive_int_env(
            "ORDER_CONFIRM_TIMEOUT_SECONDS",
            default=30,
        ),
        order_confirm_poll_seconds=positive_int_env(
            "ORDER_CONFIRM_POLL_SECONDS",
            default=1,
        ),
        post_trade_report_delay_seconds=non_negative_int_env(
            "POST_TRADE_REPORT_DELAY_SECONDS",
            default=2,
        ),
    )


def required_env(name: str) -> str:
    value = os.getenv(name, "")
    value = sanitize_env_text(value)
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value


def optional_env(name: str, default: str = "") -> str:
    return sanitize_env_text(os.getenv(name, default))


def positive_int_env(name: str, default: int | None = None) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        if default is None:
            raise ValueError(f"Missing required environment variable: {name}")
        return default

    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got: {raw_value}") from exc

    if value <= 0:
        raise ValueError(f"{name} must be greater than 0, got: {value}")
    return value


def non_negative_int_env(name: str, default: int = 0) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default

    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got: {raw_value}") from exc

    if value < 0:
        raise ValueError(f"{name} must be 0 or greater, got: {value}")
    return value


def bool_env(name: str, default: bool) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default

    normalized = sanitize_env_text(raw_value).lower()
    if normalized in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "no", "n", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean-like value, got: {raw_value}")


def time_env(name: str, default: clock_time) -> clock_time:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default

    sanitized = sanitize_env_text(raw_value)
    try:
        return datetime.strptime(sanitized, "%H:%M").time()
    except ValueError as exc:
        raise ValueError(
            f"{name} must use HH:MM (24-hour) format, got: {raw_value}"
        ) from exc


def timezone_env(name: str, default: str) -> str:
    value = optional_env(name, default)
    try:
        ZoneInfo(value)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"{name} is not a valid IANA timezone: {value}") from exc
    return value


def parse_orders(raw_value: str) -> List[OrderConfig]:
    stripped = raw_value.strip()
    if not stripped:
        raise ValueError("DCA_ORDERS must not be empty")

    if stripped.startswith("["):
        return parse_orders_json(stripped)
    return parse_orders_compact(stripped)


def parse_orders_json(raw_value: str) -> List[OrderConfig]:
    try:
        payload = json.loads(raw_value)
    except json.JSONDecodeError as exc:
        raise ValueError("DCA_ORDERS JSON is invalid") from exc

    if not isinstance(payload, list) or not payload:
        raise ValueError("DCA_ORDERS JSON must be a non-empty list")

    orders: List[OrderConfig] = []
    for item in payload:
        if not isinstance(item, dict):
            raise ValueError("Each order in DCA_ORDERS JSON must be an object")
        orders.append(
            OrderConfig(
                market=normalize_market(str(item.get("market", ""))),
                volume=parse_decimal(str(item.get("volume", ""))),
            )
        )
    return orders


def parse_orders_compact(raw_value: str) -> List[OrderConfig]:
    orders: List[OrderConfig] = []
    for chunk in raw_value.split(","):
        item = chunk.strip()
        if not item:
            continue
        if ":" not in item:
            raise ValueError(
                "Compact DCA_ORDERS format must look like btc/twd:0.0001,eth/twd:0.0037"
            )
        market, volume = item.split(":", 1)
        orders.append(
            OrderConfig(
                market=normalize_market(market),
                volume=parse_decimal(volume),
            )
        )

    if not orders:
        raise ValueError("DCA_ORDERS must contain at least one order")
    return orders


def normalize_market(value: str) -> str:
    market = sanitize_env_text(value).lower()
    if not market:
        raise ValueError("market must not be empty")
    return market


def normalize_currency(value: str) -> str:
    currency = sanitize_env_text(value).lower()
    if not currency:
        raise ValueError("REPORT_QUOTE_CURRENCY must not be empty")
    return currency


def parse_decimal(value: str) -> Decimal:
    stripped = sanitize_env_text(value)
    if not stripped:
        raise ValueError("volume must not be empty")
    try:
        decimal_value = Decimal(stripped)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal volume: {value}") from exc
    if decimal_value <= 0:
        raise ValueError(f"volume must be greater than 0, got: {value}")
    return decimal_value


def sanitize_env_text(value: str) -> str:
    return value.strip(STRIP_CHARS)


def sanitize_base_url(value: str) -> str:
    sanitized = sanitize_env_text(value).rstrip("/")
    if not sanitized.startswith(("http://", "https://")):
        raise ValueError(
            "MAX_BASE_URL must start with http:// or https://, got: "
            f"{sanitized}"
        )
    return sanitized


def sanitize_order_path(value: str) -> str:
    sanitized = sanitize_env_text(value)
    if not sanitized.startswith("/"):
        sanitized = f"/{sanitized}"
    return sanitized
