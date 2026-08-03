from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

from app.client import MaxApiError, MaxClient


ZERO = Decimal("0")
ONE = Decimal("1")


@dataclass(frozen=True)
class AssetPosition:
    currency: str
    available: Decimal
    locked: Decimal
    staked: Decimal
    price_in_quote: Decimal | None

    @property
    def total(self) -> Decimal:
        return self.available + self.locked + self.staked

    @property
    def total_value(self) -> Decimal | None:
        if self.price_in_quote is None:
            return None
        return self.total * self.price_in_quote

    @property
    def available_value(self) -> Decimal | None:
        if self.price_in_quote is None:
            return None
        return self.available * self.price_in_quote

    @property
    def locked_value(self) -> Decimal | None:
        if self.price_in_quote is None:
            return None
        return self.locked * self.price_in_quote

    @property
    def staked_value(self) -> Decimal | None:
        if self.price_in_quote is None:
            return None
        return self.staked * self.price_in_quote


@dataclass(frozen=True)
class MarginPosition:
    currency: str
    assets: Decimal
    debt: Decimal
    price_in_quote: Decimal | None

    @property
    def asset_value(self) -> Decimal | None:
        if self.price_in_quote is None:
            return None
        return self.assets * self.price_in_quote

    @property
    def debt_value(self) -> Decimal | None:
        if self.price_in_quote is None:
            return None
        return self.debt * self.price_in_quote


@dataclass(frozen=True)
class PortfolioSnapshot:
    created_at: datetime
    quote_currency: str
    spot_positions: Tuple[AssetPosition, ...]
    margin_positions: Tuple[MarginPosition, ...] = ()
    margin_ad_ratio: Decimal | None = None
    warnings: Tuple[str, ...] = ()

    @property
    def spot_available_value(self) -> Decimal:
        return sum_values(position.available_value for position in self.spot_positions)

    @property
    def spot_locked_value(self) -> Decimal:
        return sum_values(position.locked_value for position in self.spot_positions)

    @property
    def spot_staked_value(self) -> Decimal:
        return sum_values(position.staked_value for position in self.spot_positions)

    @property
    def spot_total_value(self) -> Decimal:
        return sum_values(position.total_value for position in self.spot_positions)

    @property
    def margin_asset_value(self) -> Decimal:
        return sum_values(position.asset_value for position in self.margin_positions)

    @property
    def margin_debt_value(self) -> Decimal:
        return sum_values(position.debt_value for position in self.margin_positions)

    @property
    def net_worth(self) -> Decimal:
        return self.spot_total_value + self.margin_asset_value - self.margin_debt_value


def build_portfolio_snapshot(
    client: MaxClient,
    quote_currency: str,
    created_at: datetime,
) -> PortfolioSnapshot:
    quote_currency = quote_currency.lower()
    spot_accounts = client.get_accounts("spot")

    warnings: List[str] = []
    try:
        margin_accounts = client.get_accounts("m")
    except MaxApiError:
        margin_accounts = []
        warnings.append("槓桿錢包資料暫時無法取得")

    currencies = {
        str(account.get("currency", "")).lower()
        for account in [*spot_accounts, *margin_accounts]
        if has_nonzero_account_value(account)
    }
    rates = fetch_conversion_rates(client, currencies, quote_currency)

    spot_positions = tuple(
        sorted(
            (
                AssetPosition(
                    currency=str(account.get("currency", "")).lower(),
                    available=decimal_from(account.get("balance")),
                    locked=decimal_from(account.get("locked")),
                    staked=decimal_from(account.get("staked")),
                    price_in_quote=rates.get(
                        str(account.get("currency", "")).lower()
                    ),
                )
                for account in spot_accounts
                if spot_account_total(account) != ZERO
            ),
            key=lambda position: (
                position.total_value is not None,
                position.total_value or ZERO,
            ),
            reverse=True,
        )
    )

    margin_positions = tuple(
        sorted(
            (
                MarginPosition(
                    currency=str(account.get("currency", "")).lower(),
                    assets=(
                        decimal_from(account.get("balance"))
                        + decimal_from(account.get("locked"))
                    ),
                    debt=(
                        decimal_from(account.get("principal"))
                        + decimal_from(account.get("interest"))
                    ),
                    price_in_quote=rates.get(
                        str(account.get("currency", "")).lower()
                    ),
                )
                for account in margin_accounts
                if margin_account_total(account) != ZERO
            ),
            key=lambda position: (
                position.asset_value is not None,
                (position.asset_value or ZERO) - (position.debt_value or ZERO),
            ),
            reverse=True,
        )
    )

    unpriced = sorted(
        {
            position.currency.upper()
            for position in [*spot_positions, *margin_positions]
            if position.price_in_quote is None
        }
    )
    if unpriced:
        warnings.append(
            f"{', '.join(unpriced)} 無法換算為 {quote_currency.upper()}，未列入總估值"
        )

    margin_ad_ratio: Decimal | None = None
    if any(
        position.assets != ZERO or position.debt != ZERO
        for position in margin_positions
    ):
        try:
            ratio_payload = client.get_margin_ad_ratio()
            margin_ad_ratio = decimal_from(ratio_payload.get("ad_ratio"))
        except MaxApiError:
            warnings.append("槓桿錢包資產負債比暫時無法取得")

    return PortfolioSnapshot(
        created_at=created_at,
        quote_currency=quote_currency,
        spot_positions=spot_positions,
        margin_positions=margin_positions,
        margin_ad_ratio=margin_ad_ratio,
        warnings=tuple(warnings),
    )


def fetch_conversion_rates(
    client: MaxClient,
    currencies: Iterable[str],
    quote_currency: str,
) -> Dict[str, Decimal]:
    requested = {currency.lower() for currency in currencies if currency}
    requested.add(quote_currency)
    markets = client.get_markets()
    market_ids = [
        str(market.get("id", ""))
        for market in markets
        if market.get("id")
    ]
    tickers = client.get_tickers(market_ids)
    ticker_by_market = {
        str(ticker.get("market", "")): ticker
        for ticker in tickers
        if ticker.get("market")
    }

    graph: Dict[str, List[Tuple[str, Decimal]]] = {}
    for market in markets:
        market_id = str(market.get("id", ""))
        base = str(market.get("base_unit", "")).lower()
        quote = str(market.get("quote_unit", "")).lower()
        ticker = ticker_by_market.get(market_id, {})
        last = decimal_from(ticker.get("last"))
        if not base or not quote or last <= ZERO:
            continue
        graph.setdefault(base, []).append((quote, last))
        graph.setdefault(quote, []).append((base, ONE / last))

    rates: Dict[str, Decimal] = {}
    for currency in requested:
        rate = find_conversion_rate(graph, currency, quote_currency)
        if rate is not None:
            rates[currency] = rate
    return rates


def find_conversion_rate(
    graph: Mapping[str, Sequence[Tuple[str, Decimal]]],
    source: str,
    target: str,
) -> Decimal | None:
    if source == target:
        return ONE

    queue = deque([(source, ONE)])
    visited = {source}
    while queue:
        currency, accumulated_rate = queue.popleft()
        for neighbor, edge_rate in graph.get(currency, ()):
            if neighbor in visited:
                continue
            next_rate = accumulated_rate * edge_rate
            if neighbor == target:
                return next_rate
            visited.add(neighbor)
            queue.append((neighbor, next_rate))
    return None


def format_daily_report(snapshot: PortfolioSnapshot) -> str:
    net_worth = snapshot.net_worth
    lines = [
        "📊 MAX 每日資金日報",
        f"🕘 {snapshot.created_at.strftime('%Y-%m-%d %H:%M')} ({timezone_label(snapshot.created_at)})",
        "",
        f"💰 全帳戶淨值：約 {format_money(net_worth, snapshot.quote_currency)}",
        f"• 可用：{format_money(snapshot.spot_available_value, snapshot.quote_currency)} "
        f"({format_ratio(snapshot.spot_available_value, net_worth)})",
        f"• 鎖定（含掛單）：{format_money(snapshot.spot_locked_value, snapshot.quote_currency)} "
        f"({format_ratio(snapshot.spot_locked_value, net_worth)})",
        f"• 放貸／理財質押：{format_money(snapshot.spot_staked_value, snapshot.quote_currency)} "
        f"({format_ratio(snapshot.spot_staked_value, net_worth)})",
    ]

    staked_positions = [
        position for position in snapshot.spot_positions if position.staked != ZERO
    ]
    lines.extend(["", "📈 放貸／理財比例（MAX API: staked）"])
    if staked_positions:
        for position in staked_positions:
            lines.append(
                f"• {position.currency.upper()}：{format_amount(position.staked)} / "
                f"{format_amount(position.total)}（{format_ratio(position.staked, position.total)}）"
            )
    else:
        lines.append("• 目前 staked 金額為 0")
    lines.append(
        f"• 占全帳戶淨值：{format_ratio(snapshot.spot_staked_value, net_worth)}"
    )

    lines.extend(["", "🪙 現貨資產"])
    if not snapshot.spot_positions:
        lines.append("• 目前無餘額")
    for position in snapshot.spot_positions:
        if position.total_value is None:
            value_text = "無報價，未列入估值"
        else:
            value_text = f"約 {format_money(position.total_value, snapshot.quote_currency)}"
        lines.append(
            f"• {position.currency.upper()} {format_amount(position.total)} ≈ {value_text}"
        )
        if position.locked != ZERO or position.staked != ZERO:
            lines.append(
                f"  可用 {format_amount(position.available)}｜鎖定 {format_amount(position.locked)}"
                f"｜放貸/理財 {format_amount(position.staked)}"
            )

    if snapshot.margin_positions:
        lines.extend(
            [
                "",
                "⚖️ 槓桿錢包",
                f"• 資產：{format_money(snapshot.margin_asset_value, snapshot.quote_currency)}",
                f"• 負債：{format_money(snapshot.margin_debt_value, snapshot.quote_currency)}",
                "• 淨值："
                f"{format_money(snapshot.margin_asset_value - snapshot.margin_debt_value, snapshot.quote_currency)}",
            ]
        )
        if snapshot.margin_ad_ratio is not None:
            lines.append(f"• 資產負債比：{format_decimal(snapshot.margin_ad_ratio, 4)}")

    if snapshot.warnings:
        lines.extend(["", "⚠️ 資料提醒"])
        lines.extend(f"• {warning}" for warning in snapshot.warnings)

    lines.extend(["", "估值使用 MAX 最新成交價，實際可變現金額可能不同。"])
    return "\n".join(lines)


def decimal_from(value: Any) -> Decimal:
    if value in (None, ""):
        return ZERO
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise MaxApiError(f"MAX API returned an invalid decimal value: {value!r}") from exc


def spot_account_total(account: Mapping[str, Any]) -> Decimal:
    return sum(
        (decimal_from(account.get(key)) for key in ("balance", "locked", "staked")),
        ZERO,
    )


def margin_account_total(account: Mapping[str, Any]) -> Decimal:
    return sum(
        (
            decimal_from(account.get(key))
            for key in ("balance", "locked", "principal", "interest")
        ),
        ZERO,
    )


def has_nonzero_account_value(account: Mapping[str, Any]) -> bool:
    return spot_account_total(account) != ZERO or margin_account_total(account) != ZERO


def sum_values(values: Iterable[Decimal | None]) -> Decimal:
    return sum((value for value in values if value is not None), ZERO)


def format_amount(value: Decimal) -> str:
    return format_decimal(value, 8)


def format_decimal(value: Decimal, places: int) -> str:
    rendered = f"{value:,.{places}f}"
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered or "0"


def format_money(value: Decimal, currency: str) -> str:
    symbols = {
        "twd": "NT$",
        "usdt": "USDT ",
        "usdc": "USDC ",
        "btc": "BTC ",
    }
    symbol = symbols.get(currency.lower(), f"{currency.upper()} ")
    return f"{symbol}{value:,.2f}"


def format_ratio(numerator: Decimal, denominator: Decimal) -> str:
    if denominator <= ZERO:
        return "—"
    return f"{(numerator / denominator * Decimal('100')):.2f}%"


def timezone_label(value: datetime) -> str:
    if value.tzinfo is None:
        return "local"
    return getattr(value.tzinfo, "key", None) or value.tzname() or "local"
