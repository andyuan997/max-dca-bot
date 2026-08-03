from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, List

import requests

from app.config import Settings


class MaxApiError(RuntimeError):
    pass


@dataclass
class MaxClient:
    settings: Settings
    _last_nonce: int = field(default=0, init=False, repr=False)

    def create_market_buy_order(
        self,
        market: str,
        volume: Decimal,
        client_oid: str | None = None,
    ) -> Dict[str, Any]:
        body = {
            "market": market.replace("/", "").lower(),
            "side": "buy",
            "volume": format_decimal(volume),
            "ord_type": "market",
        }
        if client_oid:
            body["client_oid"] = client_oid
        data = self._private_request("POST", self.settings.order_path, body)
        if not isinstance(data, dict):
            raise MaxApiError("MAX create order response was not an object")
        return data

    def get_order(
        self,
        order_id: int | str | None = None,
        client_oid: str | None = None,
    ) -> Dict[str, Any]:
        if order_id is None and not client_oid:
            raise ValueError("order_id or client_oid is required")
        params: Dict[str, Any] = {}
        if order_id is not None:
            params["id"] = order_id
        if client_oid:
            params["client_oid"] = client_oid

        version = "v3" if "/api/v3/" in self.settings.order_path else "v2"
        data = self._private_request("GET", f"/api/{version}/order", params)
        if not isinstance(data, dict):
            raise MaxApiError("MAX order response was not an object")
        return data

    def get_accounts(self, wallet_type: str = "spot") -> List[Dict[str, Any]]:
        if wallet_type not in {"spot", "m"}:
            raise ValueError(f"Unsupported wallet type: {wallet_type}")
        data = self._private_request(
            "GET",
            f"/api/v3/wallet/{wallet_type}/accounts",
            {},
        )
        if not isinstance(data, list):
            raise MaxApiError("MAX accounts response was not a list")
        return data

    def get_margin_ad_ratio(self) -> Dict[str, Any]:
        data = self._private_request("GET", "/api/v3/wallet/m/ad_ratio", {})
        if not isinstance(data, dict):
            raise MaxApiError("MAX margin ratio response was not an object")
        return data

    def get_markets(self) -> List[Dict[str, Any]]:
        data = self._public_request("/api/v3/markets")
        if not isinstance(data, list):
            raise MaxApiError("MAX markets response was not a list")
        return data

    def get_tickers(self, markets: List[str]) -> List[Dict[str, Any]]:
        if not markets:
            return []
        data = self._public_request(
            "/api/v3/tickers",
            params={"markets[]": markets},
        )
        if not isinstance(data, list):
            raise MaxApiError("MAX tickers response was not a list")
        return data

    def _private_request(
        self,
        method: str,
        path: str,
        params: Dict[str, Any],
    ) -> Any:
        nonce = self._next_nonce()
        body = {
            **params,
            "nonce": nonce,
        }
        payload_body = {
            **body,
            "path": path,
        }
        payload = base64.b64encode(
            json.dumps(
                payload_body,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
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

        request_kwargs: Dict[str, Any] = {
            "method": method.upper(),
            "url": f"{self.settings.base_url}{path}",
            "headers": headers,
            "timeout": self.settings.request_timeout_seconds,
        }
        if method.upper() == "GET":
            request_kwargs["params"] = body
        else:
            request_kwargs["json"] = body

        try:
            response = requests.request(**request_kwargs)
        except requests.RequestException as exc:
            raise MaxApiError(
                f"MAX API request failed before receiving a response ({type(exc).__name__})"
            ) from None

        return self._parse_response(response)

    def _public_request(
        self,
        path: str,
        params: Dict[str, Any] | None = None,
    ) -> Any:
        try:
            response = requests.get(
                f"{self.settings.base_url}{path}",
                params=params,
                timeout=self.settings.request_timeout_seconds,
            )
        except requests.RequestException as exc:
            raise MaxApiError(
                f"MAX public API request failed before receiving a response ({type(exc).__name__})"
            ) from None
        return self._parse_response(response)

    def _parse_response(self, response: requests.Response) -> Any:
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

    def _next_nonce(self) -> int:
        nonce = max(int(time.time() * 1000), self._last_nonce + 1)
        self._last_nonce = nonce
        return nonce


def format_decimal(value: Decimal) -> str:
    return format(value.normalize(), "f")
