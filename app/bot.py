from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

from app.client import MaxApiError, MaxClient
from app.config import OrderConfig, Settings, load_settings
from app.daily_report import next_report_at, send_report_with_retries
from app.report import decimal_from, format_amount, format_money
from app.telegram import TelegramClient, TelegramError


LOGGER = logging.getLogger("max_dca_bot")
TERMINAL_ORDER_STATES = {"done", "cancel"}


@dataclass(frozen=True)
class PurchaseResult:
    order: OrderConfig
    status: str
    order_id: str = ""
    executed_volume: Decimal = Decimal("0")
    average_price: Decimal = Decimal("0")
    client_oid: str = ""


def run() -> None:
    configure_logging()
    settings = load_settings()
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        raise ValueError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required")

    client = MaxClient(settings)
    telegram = TelegramClient(
        bot_token=settings.telegram_bot_token,
        chat_id=settings.telegram_chat_id,
        timeout_seconds=settings.request_timeout_seconds,
    )
    LOGGER.info(
        "Starting MAX daily DCA bot with %s order(s), schedule=%s %s, dry_run=%s",
        len(settings.orders),
        settings.daily_report_time.strftime("%H:%M"),
        settings.daily_report_timezone,
        settings.dry_run,
    )
    run_forever(settings, client, telegram)


def run_forever(
    settings: Settings,
    client: MaxClient,
    telegram: TelegramClient,
) -> None:
    timezone = ZoneInfo(settings.daily_report_timezone)
    while True:
        now = datetime.now(timezone)
        scheduled_at = next_report_at(now, settings.daily_report_time)
        wait_seconds = max(0.0, (scheduled_at - now).total_seconds())
        LOGGER.info("Next buy-and-report cycle is scheduled for %s", scheduled_at.isoformat())
        time.sleep(wait_seconds)
        execute_daily_workflow(settings, client, telegram, scheduled_at)


def execute_daily_workflow(
    settings: Settings,
    client: MaxClient,
    telegram: TelegramClient,
    started_at: datetime,
) -> List[PurchaseResult]:
    results = execute_cycle(settings, client, started_at)
    for result in results:
        if result.status != "success":
            LOGGER.warning(
                "Purchase was not confirmed successful; Telegram success notification skipped: "
                "market=%s status=%s",
                result.order.normalized_market,
                result.status,
            )
            continue
        try:
            telegram.send_message(format_purchase_notification(result, started_at))
        except TelegramError:
            LOGGER.exception(
                "Failed to send purchase notification for market=%s",
                result.order.normalized_market,
            )

    if settings.post_trade_report_delay_seconds:
        time.sleep(settings.post_trade_report_delay_seconds)
    # Report retries never repeat the purchase cycle, which prevents duplicate buys.
    send_report_with_retries(settings)
    return results


def execute_cycle(
    settings: Settings,
    client: MaxClient,
    started_at: datetime,
) -> List[PurchaseResult]:
    LOGGER.info("Executing daily DCA cycle at %s", started_at.isoformat())
    results: List[PurchaseResult] = []
    for index, order in enumerate(settings.orders, start=1):
        client_oid = build_client_oid(started_at, index, order)
        if settings.dry_run:
            LOGGER.info(
                "[DRY_RUN] Would place market buy: market=%s volume=%s client_oid=%s",
                order.normalized_market,
                order.volume,
                client_oid,
            )
            results.append(
                PurchaseResult(
                    order=order,
                    status="dry_run",
                    client_oid=client_oid,
                )
            )
            continue

        try:
            result = submit_and_confirm_order(
                settings=settings,
                client=client,
                order=order,
                client_oid=client_oid,
            )
        except Exception:
            LOGGER.exception(
                "Unexpected failure while processing market buy: market=%s volume=%s",
                order.normalized_market,
                order.volume,
            )
            result = PurchaseResult(
                order=order,
                status="failed",
                client_oid=client_oid,
            )
        results.append(result)
    return results


def submit_and_confirm_order(
    settings: Settings,
    client: MaxClient,
    order: OrderConfig,
    client_oid: str,
) -> PurchaseResult:
    try:
        response = client.create_market_buy_order(
            order.market,
            order.volume,
            client_oid=client_oid,
        )
    except MaxApiError:
        LOGGER.warning(
            "Order submission response was unsuccessful; checking client_oid=%s before giving up",
            client_oid,
        )
        response = recover_order_by_client_oid(client, client_oid)
        if response is None:
            return PurchaseResult(
                order=order,
                status="failed",
                client_oid=client_oid,
            )

    return wait_for_terminal_order(
        settings=settings,
        client=client,
        order=order,
        client_oid=client_oid,
        initial_response=response,
    )


def recover_order_by_client_oid(
    client: MaxClient,
    client_oid: str,
    attempts: int = 3,
) -> Dict[str, Any] | None:
    for attempt in range(attempts):
        try:
            return client.get_order(client_oid=client_oid)
        except MaxApiError:
            if attempt + 1 < attempts:
                time.sleep(1)
    return None


def wait_for_terminal_order(
    settings: Settings,
    client: MaxClient,
    order: OrderConfig,
    client_oid: str,
    initial_response: Dict[str, Any],
) -> PurchaseResult:
    latest = initial_response
    if str(latest.get("state", "")).lower() in TERMINAL_ORDER_STATES:
        return classify_order(order, client_oid, latest)

    order_id = latest.get("id")
    if order_id is None:
        return PurchaseResult(
            order=order,
            status="pending",
            client_oid=client_oid,
        )

    deadline = time.monotonic() + settings.order_confirm_timeout_seconds
    while time.monotonic() < deadline:
        time.sleep(settings.order_confirm_poll_seconds)
        try:
            latest = client.get_order(order_id=order_id)
        except MaxApiError:
            LOGGER.warning("Could not refresh MAX order id=%s", order_id)
            continue
        if str(latest.get("state", "")).lower() in TERMINAL_ORDER_STATES:
            return classify_order(order, client_oid, latest)

    return PurchaseResult(
        order=order,
        status="pending",
        order_id=str(order_id),
        executed_volume=decimal_from(latest.get("executed_volume")),
        average_price=decimal_from(latest.get("avg_price")),
        client_oid=client_oid,
    )


def classify_order(
    order: OrderConfig,
    client_oid: str,
    response: Dict[str, Any],
) -> PurchaseResult:
    state = str(response.get("state", "")).lower()
    executed_volume = decimal_from(response.get("executed_volume"))
    if state == "done" and executed_volume > 0:
        status = "success"
    elif state == "cancel" and executed_volume > 0:
        status = "partial"
    elif state == "cancel":
        status = "failed"
    else:
        status = "pending"
    return PurchaseResult(
        order=order,
        status=status,
        order_id=str(response.get("id", "")),
        executed_volume=executed_volume,
        average_price=decimal_from(response.get("avg_price")),
        client_oid=client_oid,
    )


def format_purchase_notification(result: PurchaseResult, started_at: datetime) -> str:
    market_label = result.order.market.upper()
    base_currency, quote_currency = split_market(result.order.market)
    timestamp = started_at.strftime("%Y-%m-%d %H:%M")

    if result.status == "success":
        title = "✅ MAX 定投購買成功"
        details = [
            f"交易對：{market_label}",
            f"成交數量：{format_amount(result.executed_volume)} {base_currency.upper()}",
            f"平均成交價：{format_money(result.average_price, quote_currency)}",
            "成交金額：約 "
            f"{format_money(result.executed_volume * result.average_price, quote_currency)}",
        ]
    elif result.status == "partial":
        title = "⚠️ MAX 定投部分成交後取消"
        details = [
            f"交易對：{market_label}",
            f"已成交：{format_amount(result.executed_volume)} {base_currency.upper()}",
            f"平均成交價：{format_money(result.average_price, quote_currency)}",
        ]
    elif result.status == "pending":
        title = "⏳ MAX 定投訂單待確認"
        details = [
            f"交易對：{market_label}",
            f"預計買入：{format_amount(result.order.volume)} {base_currency.upper()}",
            "訂單已送出，但尚未在確認期限內完成，請至 MAX 查看。",
        ]
    elif result.status == "dry_run":
        title = "🧪 MAX 定投模擬"
        details = [
            f"交易對：{market_label}",
            f"模擬買入：{format_amount(result.order.volume)} {base_currency.upper()}",
            "DRY_RUN=true，沒有送出真實訂單。",
        ]
    else:
        title = "❌ MAX 定投購買失敗"
        details = [
            f"交易對：{market_label}",
            f"預計買入：{format_amount(result.order.volume)} {base_currency.upper()}",
            "MAX 未確認訂單成立，請查看服務日誌與帳戶狀態。",
        ]

    if result.order_id:
        details.append(f"訂單編號：{result.order_id}")
    details.append(f"時間：{timestamp} ({timezone_label(started_at)})")
    return "\n".join([title, *details])


def build_client_oid(started_at: datetime, index: int, order: OrderConfig) -> str:
    value = (
        f"dca-{started_at.strftime('%Y%m%d')}-{index}-{order.normalized_market}"
    )
    return value[:36]


def split_market(market: str) -> tuple[str, str]:
    normalized = market.lower()
    if "/" in normalized:
        base, quote = normalized.split("/", 1)
        return base, quote
    return normalized, "twd"


def timezone_label(value: datetime) -> str:
    if value.tzinfo is None:
        return "local"
    return getattr(value.tzinfo, "key", None) or value.tzname() or "local"


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
