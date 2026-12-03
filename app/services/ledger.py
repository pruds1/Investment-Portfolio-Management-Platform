"""Cash and position ledger.

Buys and sells use average cost. Deposits and withdrawals are the only external
cash flows. Dividends increase cash and do not change share count.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


def money(value: float) -> float:
    return round(float(value) + 1e-10, 2)


def shares(value: float) -> float:
    return round(float(value) + 1e-12, 6)


@dataclass
class TxEvent:
    type: str
    executed_on: date
    sequence: int = 0
    symbol: str | None = None
    quantity: float | None = None
    price: float | None = None
    amount: float | None = None
    fees: float = 0.0


@dataclass
class ApplyResult:
    amount: float
    price: float | None
    quantity: float | None
    fees: float
    realized_pnl: float | None


@dataclass
class Ledger:
    cash: float = 0.0
    quantity: dict[str, float] = field(default_factory=dict)
    cost: dict[str, float] = field(default_factory=dict)


def apply_event(state: Ledger, event: TxEvent) -> ApplyResult:
    """Apply one booked event. Raises ValueError when the ledger cannot accept it."""
    kind = event.type
    fees = money(event.fees or 0)
    if fees < 0:
        raise ValueError("Fees cannot be negative")

    if kind == "DEPOSIT":
        amount = money(event.amount or 0)
        if amount <= 0:
            raise ValueError("Deposit amount must be positive")
        state.cash = money(state.cash + amount)
        return ApplyResult(amount=amount, price=None, quantity=None, fees=0.0, realized_pnl=None)

    if kind == "WITHDRAWAL":
        amount = money(event.amount or 0)
        if amount <= 0:
            raise ValueError("Withdrawal amount must be positive")
        if amount > money(state.cash) + 0.001:
            raise ValueError("Insufficient cash")
        state.cash = money(state.cash - amount)
        return ApplyResult(amount=amount, price=None, quantity=None, fees=0.0, realized_pnl=None)

    symbol = (event.symbol or "").upper()
    if not symbol:
        raise ValueError("Symbol is required")

    if kind == "DIVIDEND":
        held = state.quantity.get(symbol, 0.0)
        if held <= 1e-8:
            raise ValueError(f"Cannot book a dividend for {symbol} without a position")
        amount = money(event.amount or 0)
        if amount <= 0:
            raise ValueError("Dividend amount must be positive")
        state.cash = money(state.cash + amount)
        return ApplyResult(amount=amount, price=None, quantity=None, fees=0.0, realized_pnl=None)

    if kind not in {"BUY", "SELL"}:
        raise ValueError(f"Unknown transaction type {kind}")

    quantity = shares(event.quantity or 0)
    price = round(float(event.price or 0), 4)
    if quantity <= 0:
        raise ValueError("Quantity must be positive")
    if price <= 0:
        raise ValueError("Price must be positive")

    if kind == "BUY":
        cost_added = quantity * price + fees
        if money(cost_added) > money(state.cash) + 0.001:
            raise ValueError("Insufficient cash")
        state.cash = money(state.cash - cost_added)
        state.quantity[symbol] = shares(state.quantity.get(symbol, 0.0) + quantity)
        state.cost[symbol] = state.cost.get(symbol, 0.0) + cost_added
        return ApplyResult(
            amount=money(cost_added),
            price=price,
            quantity=quantity,
            fees=fees,
            realized_pnl=None,
        )

    held = state.quantity.get(symbol, 0.0)
    if quantity > held + 1e-8:
        raise ValueError(f"Insufficient shares of {symbol}")
    basis = state.cost.get(symbol, 0.0)
    removed = basis * (quantity / held) if held else 0.0
    proceeds = quantity * price - fees
    if proceeds < -0.001:
        raise ValueError("Fees exceed sale proceeds")
    state.cash = money(state.cash + proceeds)
    remaining = held - quantity
    if remaining <= 1e-8:
        state.quantity.pop(symbol, None)
        state.cost.pop(symbol, None)
    else:
        state.quantity[symbol] = shares(remaining)
        state.cost[symbol] = max(0.0, basis - removed)
    realized = proceeds - removed
    return ApplyResult(
        amount=money(proceeds),
        price=price,
        quantity=quantity,
        fees=fees,
        realized_pnl=realized,
    )


def replay(events: list[TxEvent]) -> Ledger:
    state = Ledger()
    for event in sorted(events, key=lambda item: (item.executed_on, item.sequence)):
        apply_event(state, event)
    return state
