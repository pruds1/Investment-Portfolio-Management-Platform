"""Target-weight trade proposals, fitted so the ledger can book them."""

from __future__ import annotations

from app.services.ledger import Ledger, TxEvent, apply_event, money, shares


def propose_rebalance(
    quantities: dict[str, float],
    prices: dict[str, float],
    cash: float,
    targets: dict[str, float],
    executed_on,
) -> dict:
    if not targets:
        raise ValueError("Provide at least one target weight")
    weight_sum = 0.0
    for symbol, weight in targets.items():
        if weight < -1e-8:
            raise ValueError(f"Target weight for {symbol} cannot be negative")
        weight_sum += weight
    if weight_sum > 1.0 + 1e-6:
        raise ValueError("Target weights must sum to at most 1; the rest stays in cash")

    symbols = set(quantities) | set(targets)
    for symbol in symbols:
        price = prices.get(symbol)
        if price is None or price <= 0:
            if quantities.get(symbol, 0) <= 1e-8 and targets.get(symbol, 0) <= 0:
                continue
            raise ValueError(f"Missing price for {symbol}")

    invested = 0.0
    clean_qty: dict[str, float] = {}
    for symbol, quantity in quantities.items():
        if quantity <= 1e-8:
            continue
        invested += quantity * prices[symbol]
        clean_qty[symbol] = quantity
    total = cash + invested

    ideal = []
    for symbol in sorted(symbols):
        price = prices.get(symbol)
        if price is None or price <= 0:
            continue
        current = clean_qty.get(symbol, 0.0) * price
        target_value = total * targets.get(symbol, 0.0)
        delta = target_value - current
        if abs(delta) < 0.01:
            continue
        side = "BUY" if delta > 0 else "SELL"
        quantity = shares(abs(delta) / price)
        if quantity <= 0:
            continue
        ideal.append({"symbol": symbol, "side": side, "quantity": quantity, "price": round(price, 4)})
    ideal.sort(key=lambda trade: (0 if trade["side"] == "SELL" else 1, trade["symbol"]))

    state = Ledger(cash=money(cash), quantity=dict(clean_qty), cost={symbol: 0.0 for symbol in clean_qty})
    fitted = []
    for trade in ideal:
        quantity = trade["quantity"]
        if trade["side"] == "SELL":
            quantity = shares(min(quantity, state.quantity.get(trade["symbol"], 0.0)))
        if quantity <= 0:
            continue
        event = _event(trade["symbol"], trade["side"], quantity, trade["price"], executed_on, len(fitted) + 1)
        try:
            apply_event(state, event)
        except ValueError:
            if trade["side"] != "BUY":
                raise
            affordable = shares(max(state.cash, 0.0) / trade["price"])
            if affordable <= 0:
                continue
            event = _event(trade["symbol"], "BUY", affordable, trade["price"], executed_on, len(fitted) + 1)
            apply_event(state, event)
            quantity = affordable
        fitted.append(
            {
                "symbol": trade["symbol"],
                "side": trade["side"] if trade["side"] == "SELL" or quantity == trade["quantity"] else "BUY",
                "quantity": quantity,
                "price": trade["price"],
                "notional": money(quantity * trade["price"]),
            }
        )

    return {
        "total_value": money(total),
        "cash": money(cash),
        "target_cash_weight": max(0.0, 1.0 - weight_sum),
        "trades": fitted,
        "ending_cash": state.cash,
    }


def _event(symbol: str, side: str, quantity: float, price: float, executed_on, sequence: int) -> TxEvent:
    return TxEvent(
        type=side,
        executed_on=executed_on,
        sequence=sequence,
        symbol=symbol,
        quantity=quantity,
        price=price,
        fees=0.0,
    )
