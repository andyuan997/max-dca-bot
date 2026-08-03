from __future__ import annotations

import unittest
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.report import (
    AssetPosition,
    PortfolioSnapshot,
    find_conversion_rate,
    format_daily_report,
)


class ReportTest(unittest.TestCase):
    def test_conversion_rate_can_use_cross_market(self) -> None:
        graph = {
            "sol": [("usdt", Decimal("150"))],
            "usdt": [("twd", Decimal("32"))],
        }

        self.assertEqual(
            find_conversion_rate(graph, "sol", "twd"),
            Decimal("4800"),
        )

    def test_report_contains_staked_asset_and_ratios(self) -> None:
        snapshot = PortfolioSnapshot(
            created_at=datetime(2026, 8, 3, 9, 0, tzinfo=ZoneInfo("Asia/Taipei")),
            quote_currency="twd",
            spot_positions=(
                AssetPosition(
                    currency="twd",
                    available=Decimal("1000"),
                    locked=Decimal("0"),
                    staked=Decimal("0"),
                    price_in_quote=Decimal("1"),
                ),
                AssetPosition(
                    currency="max",
                    available=Decimal("50"),
                    locked=Decimal("0"),
                    staked=Decimal("50"),
                    price_in_quote=Decimal("10"),
                ),
            ),
        )

        report = format_daily_report(snapshot)

        self.assertIn("全帳戶淨值：約 NT$2,000.00", report)
        self.assertIn("MAX：50 / 100（50.00%）", report)
        self.assertIn("占全帳戶淨值：25.00%", report)
        self.assertIn("Asia/Taipei", report)


if __name__ == "__main__":
    unittest.main()
