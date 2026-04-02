from __future__ import annotations

import json
import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import List

from dotenv import load_dotenv


DEFAULT_BASE_URL = "https://max-api.maicoin.com"
DEFAULT_ORDER_PATH = "/api/v2/orders"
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


def load_settings() -> Settings:
    load_dotenv()
    access_key = required_env("MAX_ACCESS_KEY")
    secret_key = required_env("MAX_SECRET_KEY")
    interval_hours = positive_int_env("DCA_INTERVAL_HOURS")
    orders = parse_orders(required_env("DCA_ORDERS"))
    base_url = sanitize_base_url(os.getenv("MAX_BASE_URL", DEFAULT_BASE_URL))
    order_path = sanitize_order_path(os.getenv("MAX_ORDER_PATH", DEFAULT_ORDER_PATH))
    dry_run = bool_env("DRY_RUN", default=True)
    request_timeout_seconds = positive_int_env(
        "REQUEST_TIMEOUT_SECONDS",
        default=15,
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
    )


def required_env(name: str) -> str:
    value = os.getenv(name, "")
    value = sanitize_env_text(value)
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value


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
