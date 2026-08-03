from __future__ import annotations

import os
import unittest
from datetime import time
from unittest.mock import patch

from app.config import time_env, timezone_env


class ConfigTest(unittest.TestCase):
    def test_time_env_accepts_24_hour_hh_mm(self) -> None:
        with patch.dict(os.environ, {"TEST_REPORT_TIME": "09:05"}):
            self.assertEqual(
                time_env("TEST_REPORT_TIME", time(hour=1)),
                time(hour=9, minute=5),
            )

    def test_time_env_rejects_invalid_value(self) -> None:
        with patch.dict(os.environ, {"TEST_REPORT_TIME": "25:00"}):
            with self.assertRaisesRegex(ValueError, "HH:MM"):
                time_env("TEST_REPORT_TIME", time(hour=1))

    def test_timezone_env_validates_iana_name(self) -> None:
        with patch.dict(os.environ, {"TEST_REPORT_TZ": "Asia/Taipei"}):
            self.assertEqual(
                timezone_env("TEST_REPORT_TZ", "UTC"),
                "Asia/Taipei",
            )


if __name__ == "__main__":
    unittest.main()
