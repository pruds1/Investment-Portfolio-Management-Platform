"""Portfolio ledger orchestration."""

from __future__ import annotations

import math
from datetime import date, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.errors import BadRequest, NotFound
from app.models import Holding, Instrument, Portfolio, Transaction, User
from app.schemas import PortfolioCreate, PortfolioPatch, TransactionCreate
from app.services.analytics import (
    ANNUALIZATION_DAYS,
    Snapshot,
    annualized_return,
    beta_alpha,
    build_snapshots,
    efficient_frontier,
    historical_var,
    irr_cashflows,
    linked_returns,
    max_drawdown,
    parametric_var,
    sharpe_ratio,
    time_weighted_return,
    volatility,
    xirr,
)
from app.services.catalog import DEFAULT_FRONTIER
from app.services.ledger import TxEvent, apply_event, money, replay, shares
from app.services.prices import price_on
from app.services.rebalance import propose_rebalance

TRADE_TYPES = {"DEPOSIT", "WITHDRAWAL", "BUY", "SELL", "DIVIDEND"}
MAX_WINDOW_DAYS = 8000


def _bad(exc: Exception) -> BadRequest:
    return BadRequest(str(exc))


def instrument_map(db: Session) -> dict[str, Instrument]:
    return {row.symbol: row for row in db.scalars(select(Instrument))}


def require_portfolio(db: Session, user: User, portfolio_id: int) -> Portfolio:
    portfolio = db.get(Portfolio, portfolio_id)
    if portfolio is None or portfolio.user_id != user.id:
        raise NotFound("Portfolio not found")
    return portfolio


def create_portfolio(db: Session, user: User, payload: PortfolioCreate) -> Portfolio:
    name = payload.name.strip()
    if not name:
        raise BadRequest("Name is required")
    currency = payload.base_currency.strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise BadRequest("Base currency must be a 3-letter code")
    benchmark = payload.benchmark_symbol.strip().upper()
    if db.get(Instrument, benchmark) is None:
        raise BadRequest(f"Unknown benchmark {benchmark}")
    portfolio = Portfolio(
        user_id=user.id,
        name=name,
        base_currency=currency,
        benchmark_symbol=benchmark,
    )
    db.add(portfolio)
    db.commit()
    db.refresh(portfolio)
    return portfolio


def update_portfolio(db: Session, portfolio: Portfolio, payload: PortfolioPatch) -> Portfolio:
    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise BadRequest("Name is required")
        portfolio.name = name
    if payload.base_currency is not None:
        currency = payload.base_currency.strip().upper()
        if len(currency) != 3 or not currency.isalpha():
            raise BadRequest("Base currency must be a 3-letter code")
        portfolio.base_currency = currency
    if payload.benchmark_symbol is not None:
        benchmark = payload.benchmark_symbol.strip().upper()
        if db.get(Instrument, benchmark) is None:
            raise BadRequest(f"Unknown benchmark {benchmark}")
        portfolio.benchmark_symbol = benchmark
    db.commit()
    db.refresh(portfolio)
    return portfolio


def load_events(db: Session, portfolio_id: int) -> list[TxEvent]:
    rows = db.scalars(
        select(Transaction)
        .where(Transaction.portfolio_id == portfolio_id)
        .order_by(Transaction.executed_on, Transaction.id)
    )
    return [
        TxEvent(
            type=row.type,
            executed_on=row.executed_on,
            sequence=row.id,
            symbol=row.symbol,
            quantity=row.quantity,
            price=row.price,
            amount=row.amount,
            fees=row.fees or 0.0,
        )
        for row in rows
    ]


def _sync_holdings(db: Session, portfolio_id: int, events: list[TxEvent]) -> None:
    state = replay(events)
    db.execute(delete(Holding).where(Holding.portfolio_id == portfolio_id))
    db.flush()
    for symbol, quantity in state.quantity.items():
        if quantity <= 1e-8:
            continue
        basis = state.cost.get(symbol, 0.0)
        db.add(
            Holding(
                portfolio_id=portfolio_id,
                symbol=symbol,
                quantity=quantity,
                avg_cost=(basis / quantity) if quantity else 0.0,
            )
        )


def stage_transaction(db: Session, portfolio: Portfolio, payload: TransactionCreate) -> Transaction:
    kind = payload.type.strip().upper()
    if kind not in TRADE_TYPES:
        raise BadRequest("Transaction type must be DEPOSIT, WITHDRAWAL, BUY, SELL, or DIVIDEND")
    if payload.fees < 0:
        raise BadRequest("Fees cannot be negative")
    if payload.note is not None and len(payload.note) > 500:
        raise BadRequest("Note is too long")

    symbol = payload.symbol.strip().upper() if payload.symbol else None
    if kind in {"BUY", "SELL", "DIVIDEND"}:
        if not symbol:
            raise BadRequest("Symbol is required")
        if db.get(Instrument, symbol) is None:
            raise BadRequest(f"Unknown symbol {symbol}")
    else:
        symbol = None

    events = load_events(db, portfolio.id)
    prior = [event for event in events if event.executed_on < payload.executed_on]
    same_day = [event for event in events if event.executed_on == payload.executed_on]
    sequence = max((event.sequence for event in events), default=0) + 1

    price = payload.price
    quantity = payload.quantity
    amount = payload.amount
    if kind in {"BUY", "SELL"}:
        if quantity is None or quantity <= 0:
            raise BadRequest("Quantity must be positive")
        if price is None:
            price = price_on(symbol, payload.executed_on)
        if price <= 0:
            raise BadRequest("Price must be positive")
        quantity = shares(quantity)
        price = round(float(price), 4)
    elif kind == "DIVIDEND":
        if amount is None:
            if payload.per_share is None or payload.per_share <= 0:
                raise BadRequest("Dividend requires amount or per_share")
            state = replay(prior + same_day)
            held = state.quantity.get(symbol, 0.0)
            if held <= 1e-8:
                raise BadRequest(f"Cannot book a dividend for {symbol} without a position")
            amount = money(payload.per_share * held)
        elif amount <= 0:
            raise BadRequest("Dividend amount must be positive")
    elif amount is None or amount <= 0:
        raise BadRequest("Amount must be positive")

    candidate = TxEvent(
        type=kind,
        executed_on=payload.executed_on,
        sequence=sequence,
        symbol=symbol,
        quantity=quantity,
        price=price,
        amount=amount,
        fees=payload.fees,
    )
    ordered = sorted(events + [candidate], key=lambda item: (item.executed_on, item.sequence))
    from app.services.ledger import Ledger

    state = Ledger()
    result = None
    try:
        for event in ordered:
            applied = apply_event(state, event)
            if event is candidate:
                result = applied
    except ValueError as exc:
        raise _bad(exc) from exc
    if result is None:
        raise BadRequest("Could not apply transaction")

    row = Transaction(
        portfolio_id=portfolio.id,
        type=kind,
        symbol=symbol,
        quantity=result.quantity,
        price=result.price,
        amount=result.amount,
        fees=result.fees,
        realized_pnl=result.realized_pnl,
        executed_on=payload.executed_on,
        note=payload.note.strip() if payload.note else None,
    )
    db.add(row)
    db.flush()
    candidate_saved = TxEvent(
        type=kind,
        executed_on=payload.executed_on,
        sequence=row.id,
        symbol=symbol,
        quantity=result.quantity,
        price=result.price,
        amount=result.amount if kind in {"DEPOSIT", "WITHDRAWAL", "DIVIDEND"} else result.amount,
        fees=result.fees,
    )
    # Replay stored economics. Cash movements for trades are derived from qty, price, and fees.
    stored_events = [event for event in events if event.sequence != row.id] + [candidate_saved]
    _sync_holdings(db, portfolio.id, stored_events)
    return row


def post_transaction(db: Session, portfolio: Portfolio, payload: TransactionCreate) -> Transaction:
    row = stage_transaction(db, portfolio, payload)
    db.commit()
    db.refresh(row)
    return row


def list_transactions(db: Session, portfolio: Portfolio) -> list[Transaction]:
    return list(
        db.scalars(
            select(Transaction)
            .where(Transaction.portfolio_id == portfolio.id)
            .order_by(Transaction.executed_on.desc(), Transaction.id.desc())
        )
    )


def _position_rows(snapshot: Snapshot, price_fn, meta: dict[str, Instrument], as_of: date) -> tuple[list[dict], float]:
    rows = []
    invested = 0.0
    for symbol, quantity in sorted(snapshot.quantities.items()):
        price = price_fn(symbol, as_of)
        market_value = quantity * price
        invested += market_value
        basis = snapshot.cost.get(symbol, 0.0)
        instrument = meta.get(symbol)
        rows.append(
            {
                "symbol": symbol,
                "name": instrument.name if instrument else symbol,
                "asset_class": instrument.asset_class if instrument else "unknown",
                "sector": instrument.sector if instrument else "Unknown",
                "quantity": quantity,
                "avg_cost": (basis / quantity) if quantity else 0.0,
                "price": price,
                "market_value": market_value,
                "cost_basis": basis,
                "unrealized_pnl": market_value - basis,
            }
        )
    total = snapshot.cash + invested
    for row in rows:
        row["weight"] = (row["market_value"] / total) if total > 1e-8 else 0.0
    return rows, total


def holdings_as_of(db: Session, portfolio: Portfolio, as_of: date) -> dict:
    events = load_events(db, portfolio.id)
    applicable = [event for event in events if event.executed_on <= as_of]
    state_events = applicable
    if not state_events:
        snapshot = Snapshot(as_of=as_of, value=0.0, cash=0.0, invested=0.0, external_cf=0.0)
    else:
        snapshots = build_snapshots(state_events, as_of, as_of, price_on)
        snapshot = snapshots[-1]
    meta = instrument_map(db)
    rows, total = _position_rows(snapshot, price_on, meta, as_of)
    allocation = [
        {
            "symbol": row["symbol"],
            "name": row["name"],
            "asset_class": row["asset_class"],
            "sector": row["sector"],
            "market_value": row["market_value"],
            "weight": row["weight"],
        }
        for row in rows
    ]
    if snapshot.cash > 0.005 and total > 1e-8:
        allocation.append(
            {
                "symbol": "CASH",
                "name": "Cash",
                "asset_class": "cash",
                "sector": "Cash",
                "market_value": snapshot.cash,
                "weight": snapshot.cash / total,
            }
        )
    return {
        "as_of": as_of.isoformat(),
        "cash": snapshot.cash,
        "market_value": money(total),
        "holdings": rows,
        "allocation": allocation,
    }


def portfolio_summary(db: Session, portfolio: Portfolio, as_of: date) -> dict:
    detail = holdings_as_of(db, portfolio, as_of)
    return {
        "id": portfolio.id,
        "name": portfolio.name,
        "base_currency": portfolio.base_currency,
        "benchmark_symbol": portfolio.benchmark_symbol,
        "created_at": portfolio.created_at.isoformat(),
        "as_of": detail["as_of"],
        "cash": detail["cash"],
        "market_value": detail["market_value"],
        "holdings": detail["holdings"],
    }


def performance_report(
    db: Session,
    portfolio: Portfolio,
    start: date | None,
    end: date,
    risk_free: float,
) -> dict:
    if start is not None and start > end:
        raise BadRequest("start is after end")
    if start is not None and (end - start).days > MAX_WINDOW_DAYS:
        raise BadRequest("Date range exceeds 8000 days")
    events = load_events(db, portfolio.id)
    meta = instrument_map(db)
    if not events:
        empty = holdings_as_of(db, portfolio, end)
        return _empty_report(portfolio, start, end, risk_free, empty)

    inception = min(event.executed_on for event in events)
    window_start = inception if start is None else max(start, inception)
    if window_start > end:
        empty = holdings_as_of(db, portfolio, end)
        return _empty_report(portfolio, window_start, end, risk_free, empty)

    try:
        snapshots = build_snapshots(events, window_start, end, price_on)
    except ValueError as exc:
        raise _bad(exc) from exc
    linked = linked_returns(snapshots)
    returns = [value for _, value in linked]
    twr = time_weighted_return(returns)
    span_start = snapshots[0].as_of
    span_end = snapshots[-1].as_of
    drawdown = max_drawdown([snapshot.value for snapshot in snapshots])
    peak_index = drawdown["peak_index"]
    trough_index = drawdown["trough_index"]
    benchmark_returns = []
    aligned = []
    for day, portfolio_return in linked:
        previous = day - timedelta(days=1)
        start_price = price_on(portfolio.benchmark_symbol, previous)
        end_price = price_on(portfolio.benchmark_symbol, day)
        if start_price <= 0:
            continue
        aligned.append(portfolio_return)
        benchmark_returns.append(end_price / start_price - 1.0)
    beta, alpha = beta_alpha(aligned, benchmark_returns, risk_free)
    flows = irr_cashflows(snapshots, events, window_start, end)
    current = snapshots[-1]
    rows, total = _position_rows(current, price_on, meta, end)
    base_point = next((snapshot for snapshot in snapshots if snapshot.value > 0), None)
    benchmark_scale = None
    if base_point is not None:
        base_price = price_on(portfolio.benchmark_symbol, base_point.as_of)
        if base_price > 0:
            benchmark_scale = base_point.value / base_price
    peak = snapshots[0].value
    series = []
    for snapshot in snapshots:
        peak = max(peak, snapshot.value)
        point_drawdown = 0.0 if peak <= 1e-12 else snapshot.value / peak - 1.0
        benchmark_value = None
        if benchmark_scale is not None:
            benchmark_value = price_on(portfolio.benchmark_symbol, snapshot.as_of) * benchmark_scale
        series.append(
            {
                "date": snapshot.as_of.isoformat(),
                "value": snapshot.value,
                "cash": snapshot.cash,
                "invested": snapshot.invested,
                "drawdown": point_drawdown,
                "benchmark_value": benchmark_value,
                "external_cf": snapshot.external_cf,
            }
        )
    allocation = [
        {
            "symbol": row["symbol"],
            "name": row["name"],
            "asset_class": row["asset_class"],
            "sector": row["sector"],
            "market_value": row["market_value"],
            "weight": row["weight"],
        }
        for row in rows
    ]
    if current.cash > 0.005 and total > 1e-8:
        allocation.append(
            {
                "symbol": "CASH",
                "name": "Cash",
                "asset_class": "cash",
                "sector": "Cash",
                "market_value": current.cash,
                "weight": current.cash / total,
            }
        )
    by_class: dict[str, float] = {}
    for item in allocation:
        by_class[item["asset_class"]] = by_class.get(item["asset_class"], 0.0) + item["market_value"]
    hist_var = historical_var(returns)
    param_var = parametric_var(returns)
    return {
        "portfolio_id": portfolio.id,
        "benchmark": portfolio.benchmark_symbol,
        "inception": inception.isoformat(),
        "start": window_start.isoformat(),
        "end": end.isoformat(),
        "risk_free_rate": risk_free,
        "annualization_days": ANNUALIZATION_DAYS,
        "current_value": money(total),
        "cash": current.cash,
        "twr": twr,
        "annualized_return": annualized_return(twr, span_start, span_end),
        "irr": xirr(flows),
        "volatility": volatility(returns),
        "sharpe": sharpe_ratio(returns, risk_free),
        "max_drawdown": drawdown["max_drawdown"],
        "max_drawdown_peak": snapshots[peak_index].as_of.isoformat() if isinstance(peak_index, int) else None,
        "max_drawdown_trough": snapshots[trough_index].as_of.isoformat() if isinstance(trough_index, int) else None,
        "var_95_historical": hist_var,
        "var_95_parametric": param_var,
        "var_95_historical_dollar": None if hist_var is None else hist_var * money(total),
        "var_95_parametric_dollar": None if param_var is None else param_var * money(total),
        "beta": beta,
        "alpha": alpha,
        "observations": len(returns),
        "holdings": rows,
        "allocation": allocation,
        "allocation_by_class": [
            {"asset_class": name, "market_value": value, "weight": (value / total) if total else 0.0}
            for name, value in sorted(by_class.items())
        ],
        "series": series,
    }


def _empty_report(portfolio: Portfolio, start: date | None, end: date, risk_free: float, detail: dict) -> dict:
    return {
        "portfolio_id": portfolio.id,
        "benchmark": portfolio.benchmark_symbol,
        "inception": None,
        "start": start.isoformat() if start else None,
        "end": end.isoformat(),
        "risk_free_rate": risk_free,
        "annualization_days": ANNUALIZATION_DAYS,
        "current_value": detail["market_value"],
        "cash": detail["cash"],
        "twr": 0.0,
        "annualized_return": None,
        "irr": None,
        "volatility": None,
        "sharpe": None,
        "max_drawdown": 0.0,
        "max_drawdown_peak": None,
        "max_drawdown_trough": None,
        "var_95_historical": None,
        "var_95_parametric": None,
        "var_95_historical_dollar": None,
        "var_95_parametric_dollar": None,
        "beta": None,
        "alpha": None,
        "observations": 0,
        "holdings": detail["holdings"],
        "allocation": detail["allocation"],
        "allocation_by_class": [],
        "series": [],
    }


def frontier_report(
    db: Session,
    portfolio: Portfolio,
    start: date | None,
    end: date,
    risk_free: float,
    requested: list[str] | None,
) -> dict:
    events = load_events(db, portfolio.id)
    inception = min((event.executed_on for event in events), default=end - timedelta(days=365))
    window_start = inception if start is None else start
    if window_start > end:
        raise BadRequest("start is after end")
    if (end - window_start).days < 5:
        window_start = end - timedelta(days=120)
    held = holdings_as_of(db, portfolio, end)
    held_symbols = [row["symbol"] for row in held["holdings"]]
    if requested:
        symbols = []
        for raw in requested:
            symbol = raw.strip().upper()
            if not symbol:
                continue
            if db.get(Instrument, symbol) is None:
                raise BadRequest(f"Unknown symbol {symbol}")
            if symbol not in symbols:
                symbols.append(symbol)
    elif len(held_symbols) >= 2:
        symbols = held_symbols
    else:
        symbols = list(dict.fromkeys([*held_symbols, *DEFAULT_FRONTIER]))
    if len(symbols) < 2:
        raise BadRequest("Need at least two symbols for a frontier")
    try:
        report = efficient_frontier(symbols, window_start, end, risk_free, price_on)
    except ValueError as exc:
        raise _bad(exc) from exc
    report["start"] = window_start.isoformat()
    report["end"] = end.isoformat()
    annual = performance_report(db, portfolio, window_start, end, risk_free)
    if annual["annualized_return"] is not None and annual["volatility"] is not None:
        report["portfolio"] = {
            "expected_return": annual["annualized_return"],
            "risk": annual["volatility"],
            "label": "This portfolio",
        }
    else:
        report["portfolio"] = None
    return report


def rebalance(db: Session, portfolio: Portfolio, targets: dict[str, float], as_of: date, execute: bool) -> dict:
    cleaned: dict[str, float] = {}
    for raw, weight in targets.items():
        symbol = raw.strip().upper()
        if db.get(Instrument, symbol) is None:
            raise BadRequest(f"Unknown symbol {symbol}")
        if not math.isfinite(weight):
            raise BadRequest("Weights must be finite numbers")
        cleaned[symbol] = float(weight)
    detail = holdings_as_of(db, portfolio, as_of)
    quantities = {row["symbol"]: row["quantity"] for row in detail["holdings"]}
    prices = {symbol: price_on(symbol, as_of) for symbol in set(quantities) | set(cleaned)}
    try:
        proposal = propose_rebalance(quantities, prices, detail["cash"], cleaned, as_of)
    except ValueError as exc:
        raise _bad(exc) from exc
    proposal["as_of"] = as_of.isoformat()
    proposal["executed"] = False
    proposal["transaction_ids"] = []
    if not execute:
        return proposal
    for trade in proposal["trades"]:
        payload = TransactionCreate(
            type=trade["side"],
            executed_on=as_of,
            symbol=trade["symbol"],
            quantity=trade["quantity"],
            price=trade["price"],
            fees=0,
            note="Rebalance",
        )
        row = stage_transaction(db, portfolio, payload)
        proposal["transaction_ids"].append(row.id)
    db.commit()
    proposal["executed"] = True
    return proposal
