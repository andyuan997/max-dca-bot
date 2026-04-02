from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict

import requests

from app.config import Settings


class MaxApiError(RuntimeError):
    pass


@dataclass
class MaxClient:
    settings: Settings

    def create_market_buy_order(self, market: str, volume: Decimal) -> Dict[str, Any]:
        body = {
            "market": market.replace("/", "").lower(),
            "side": "buy",
            "volume": format_decimal(volume),
            "ord_type": "market",
        }
        return self._private_request("POST", self.settings.order_path, body)

    def _private_request(
        self,
        method: str,
        path: str,
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        nonce = int(time.time() * 1000)
        body = {
            **params,
            "nonce": nonce,
        }
        payload_body = {
            **body,
            "path": path,
        }
        payload = base64.b64encode(
            json.dumps(payload_body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).decode("ascii")
        signature = hmac.new(
            self.settings.secret_key.encode("utf-8"),
            payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        headers = {
            "X-MAX-ACCESSKEY": self.settings.access_key,
            "X-MAX-PAYLOAD": payload,
            "X-MAX-SIGNATURE": signature,
            "Content-Type": "application/json",
        }

        response = requests.request(
            method=method.upper(),
            url=f"{self.settings.base_url}{path}",
            json=body,
            headers=headers,
            timeout=self.settings.request_timeout_seconds,
        )

        try:
            data = response.json()
        except ValueError as exc:
            raise MaxApiError(
                f"MAX API returned non-JSON response with status {response.status_code}"
            ) from exc

        if not response.ok:
            raise MaxApiError(
                f"MAX API request failed with status {response.status_code}: {data}"
            )
        return data


def format_decimal(value: Decimal) -> str:
    return format(value.normalize(), "f")
