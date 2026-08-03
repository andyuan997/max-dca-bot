from __future__ import annotations

import unittest
from datetime import time
from decimal import Decimal
from unittest.mock import Mock, patch

from app.client import MaxClient
from app.config import OrderConfig, Settings


def settings() -> Settings:
    return Settings(
        access_key="access",
        secret_key="secret",
        interval_hours=24,
        orders=[OrderConfig("btc/twd", Decimal("0.001"))],
        daily_report_time=time(hour=9),
    )


class MaxClientTest(unittest.TestCase):
    @patch("app.client.requests.request")
    def test_private_get_uses_query_parameters(self, request: Mock) -> None:
        response = Mock(ok=True, status_code=200)
        response.json.return_value = []
        request.return_value = response

        MaxClient(settings()).get_accounts("spot")

        kwargs = request.call_args.kwargs
        self.assertEqual(kwargs["method"], "GET")
        self.assertIn("nonce", kwargs["params"])
        self.assertNotIn("json", kwargs)

    @patch("app.client.requests.request")
    def test_order_post_still_uses_json_body(self, request: Mock) -> None:
        response = Mock(ok=True, status_code=200)
        response.json.return_value = {"id": 1}
        request.return_value = response

        MaxClient(settings()).create_market_buy_order("btc/twd", Decimal("0.001"))

        kwargs = request.call_args.kwargs
        self.assertEqual(kwargs["method"], "POST")
        self.assertEqual(kwargs["json"]["market"], "btctwd")
        self.assertNotIn("params", kwargs)

    @patch("app.client.requests.request")
    def test_order_uses_client_oid_and_can_be_queried(self, request: Mock) -> None:
        response = Mock(ok=True, status_code=200)
        response.json.side_effect = [
            {"id": 123, "state": "wait"},
            {"id": 123, "state": "done"},
        ]
        request.return_value = response
        client = MaxClient(settings())

        client.create_market_buy_order(
            "btc/twd",
            Decimal("0.001"),
            client_oid="dca-20260804-1-btctwd",
        )
        client.get_order(client_oid="dca-20260804-1-btctwd")

        create_kwargs = request.call_args_list[0].kwargs
        query_kwargs = request.call_args_list[1].kwargs
        self.assertEqual(
            create_kwargs["json"]["client_oid"],
            "dca-20260804-1-btctwd",
        )
        self.assertEqual(query_kwargs["url"].split("/")[-1], "order")
        self.assertEqual(
            query_kwargs["params"]["client_oid"],
            "dca-20260804-1-btctwd",
        )


if __name__ == "__main__":
    unittest.main()
