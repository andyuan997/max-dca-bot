from __future__ import annotations

from dataclasses import dataclass

import requests


class TelegramError(RuntimeError):
    pass


@dataclass(frozen=True)
class TelegramClient:
    bot_token: str
    chat_id: str
    timeout_seconds: int = 15

    def send_message(self, text: str) -> None:
        if not self.bot_token or not self.chat_id:
            raise TelegramError(
                "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID"
            )

        try:
            response = requests.post(
                f"https://api.telegram.org/bot{self.bot_token}/sendMessage",
                json={"chat_id": self.chat_id, "text": text},
                timeout=self.timeout_seconds,
            )
        except requests.RequestException as exc:
            # Do not include the request URL in the exception: it contains the bot token.
            raise TelegramError(
                f"Telegram request failed ({type(exc).__name__})"
            ) from None

        if response.ok:
            return

        description = "unknown error"
        try:
            payload = response.json()
            if isinstance(payload, dict):
                description = str(payload.get("description", description))
        except ValueError:
            pass
        raise TelegramError(
            f"Telegram API returned status {response.status_code}: {description}"
        )
