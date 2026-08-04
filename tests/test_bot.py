from __future__ import annotations

import unittest
from datetime import datetime, time
from decimal import Decimal
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from app.bot import (
    PurchaseResult,
    build_client_oid,
    classify_order,
    execute_daily_workflow,
    execute_cycle,
    format_purchase_notification,
    run_forever,
    submit_and_confirm_order,
)
from app.config import OrderConfig, Settings


ORDER = OrderConfig("btc/twd", Decimal("0.001"))
STARTED_AT = datetime(2026, 8, 4, 9, 0, tzinfo=ZoneInfo("Asia/Taipei"))


def settings(*, dry_run: bool = False) -> Settings:
    return Settings(
        access_key="access",
        secret_key="secret",
        interval_hours=24,
        orders=[ORDER],
        dry_run=dry_run,
        telegram_bot_token="token",
        telegram_chat_id="-100123",
        daily_report_time=time(hour=9),
        order_confirm_timeout_seconds=30,
        order_confirm_poll_seconds=1,
        post_trade_report_delay_seconds=0,
    )


class BotTest(unittest.TestCase):
    def test_client_oid_is_stable_for_day_and_order(self) -> None:
        self.assertEqual(
            build_client_oid(STARTED_AT, 1, ORDER),
            "dca-20260804-1-btctwd",
        )

    def test_done_order_with_execution_is_success(self) -> None:
        result = classify_order(
            ORDER,
            "dca-20260804-1-btctwd",
            {
                "id": 123,
                "state": "done",
                "executed_volume": "0.001",
                "avg_price": "3000000",
            },
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.executed_volume, Decimal("0.001"))

    def test_success_notification_contains_fill_details(self) -> None:
        result = PurchaseResult(
            order=ORDER,
            status="success",
            order_id="123",
            executed_volume=Decimal("0.001"),
            average_price=Decimal("3000000"),
        )

        message = format_purchase_notification(result, STARTED_AT)

        self.assertIn("購買成功", message)
        self.assertIn("成交數量：0.001 BTC", message)
        self.assertIn("成交金額：約 NT$3,000.00", message)
        self.assertIn("訂單編號：123", message)

    def test_submit_and_confirm_accepts_immediately_done_order(self) -> None:
        client = Mock()
        client.create_market_buy_order.return_value = {
            "id": 123,
            "state": "done",
            "executed_volume": "0.001",
            "avg_price": "3000000",
        }

        result = submit_and_confirm_order(
            settings(),
            client,
            ORDER,
            "dca-20260804-1-btctwd",
        )

        self.assertEqual(result.status, "success")
        client.create_market_buy_order.assert_called_once_with(
            "btc/twd",
            Decimal("0.001"),
            client_oid="dca-20260804-1-btctwd",
        )
        client.get_order.assert_not_called()

    def test_dry_run_never_calls_max_order_api(self) -> None:
        client = Mock()

        results = execute_cycle(settings(dry_run=True), client, STARTED_AT)

        self.assertEqual(results[0].status, "dry_run")
        client.create_market_buy_order.assert_not_called()

    @patch("app.bot.send_report_with_retries")
    @patch("app.bot.execute_cycle")
    def test_workflow_only_sends_success_purchase_notifications(
        self,
        cycle: Mock,
        send_report: Mock,
    ) -> None:
        success = PurchaseResult(
            order=ORDER,
            status="success",
            order_id="123",
            executed_volume=Decimal("0.001"),
            average_price=Decimal("3000000"),
        )
        failed = PurchaseResult(order=ORDER, status="failed")
        cycle.return_value = [success, failed]
        telegram = Mock()

        execute_daily_workflow(settings(), Mock(), telegram, STARTED_AT)

        telegram.send_message.assert_called_once()
        self.assertIn("購買成功", telegram.send_message.call_args.args[0])
        send_report.assert_called_once_with(settings())

    @patch("app.bot.execute_daily_workflow")
    @patch("app.bot.time.sleep", side_effect=RuntimeError("stop after first wait"))
    def test_scheduler_waits_before_first_purchase(
        self,
        sleep: Mock,
        workflow: Mock,
    ) -> None:
        with self.assertRaisesRegex(RuntimeError, "stop after first wait"):
            run_forever(settings(), Mock(), Mock())

        sleep.assert_called_once()
        workflow.assert_not_called()


if __name__ == "__main__":
    unittest.main()
