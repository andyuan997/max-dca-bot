from __future__ import annotations

import unittest
from datetime import datetime, time
from zoneinfo import ZoneInfo

from app.daily_report import next_report_at


class DailyReportScheduleTest(unittest.TestCase):
    def test_uses_same_day_before_report_time(self) -> None:
        now = datetime(2026, 8, 3, 8, 30, tzinfo=ZoneInfo("Asia/Taipei"))
        scheduled = next_report_at(now, time(hour=9))
        self.assertEqual(scheduled.day, 3)
        self.assertEqual((scheduled.hour, scheduled.minute), (9, 0))

    def test_uses_next_day_at_or_after_report_time(self) -> None:
        now = datetime(2026, 8, 3, 9, 0, tzinfo=ZoneInfo("Asia/Taipei"))
        scheduled = next_report_at(now, time(hour=9))
        self.assertEqual(scheduled.day, 4)


if __name__ == "__main__":
    unittest.main()
