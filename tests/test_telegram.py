from __future__ import annotations

import unittest
from unittest.mock import patch

import requests

from app.telegram import TelegramClient, TelegramError


class TelegramClientTest(unittest.TestCase):
    @patch("app.telegram.requests.post")
    def test_network_error_does_not_expose_bot_token(self, post) -> None:
        token = "123456:very-secret-token"
        post.side_effect = requests.ConnectionError("request failed")

        with self.assertRaises(TelegramError) as raised:
            TelegramClient(token, "-100123").send_message("hello")

        self.assertNotIn(token, str(raised.exception))


if __name__ == "__main__":
    unittest.main()
