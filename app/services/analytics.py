"""Pure performance math and the classical mean-variance frontier.

Annualization uses 365 because the synthetic market prints a close every
calendar day. External cash flows are deposits and withdrawals only.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from app.services.ledger import Ledger, TxEvent, apply_event, money

PriceFn = Callable[[str, date], float]
ANNUALIZATION_DAYS = 365
VAR_Z_95 = statistics.NormalDist().inv_cdf(0.95)


@dataclass
class Snapshot:
    as_of: date
    value: float
    cash: float
    invested: float
    external_cf: float
    quantities: dict[str, float] = field(default_factory=dict)
    cost: dict[str, float] = field(default_factory=dict)


def build_snapshots(events: list[TxEvent], start: date, end: date, price_fn: PriceFn) -> list[Snapshot]:
    """End-of-day marks from the day before ``start`` through ``end``."""
    if end < start:
        raise ValueError("end is before start")
    ordered = sorted(events, key=lambda item: (item.executed_on, item.sequence))
    state = Ledger()
    index = 0
    while index < len(ordered) and ordered[index].executed_on < start:
        apply_event(state, ordered[index])
        index += 1
    snapshots = [_mark(state, start - timedelta(days=1), price_fn, 0.0)]
    day = start
    while day <= end:
        external = 0.0
        while index < len(ordered) and ordered[index].executed_on == day:
            event = ordered[index]
            if event.type == "DEPOSIT":
                external += money(event.amount or 0)
            elif event.type == "WITHDRAWAL":
                external -= money(event.amount or 0)
            apply_event(state, event)
            index += 1
        snapshots.append(_mark(state, day, price_fn, external))
        day += timedelta(days=1)
    return snapshots


def _mark(state: Ledger, day: date, price_fn: PriceFn, external_cf: float) -> Snapshot:
    quantities: dict[str, float] = {}
    cost: dict[str, float] = {}
    invested = 0.0
    for symbol, quantity in state.quantity.items():
        if quantity <= 1e-8:
            continue
        invested += quantity * price_fn(symbol, day)
        quantities[symbol] = quantity
        cost[symbol] = state.cost.get(symbol, 0.0)
    cash = money(state.cash)
    value = money(cash + invested)
    return Snapshot(
        as_of=day,
        value=value,
        cash=cash,
        invested=invested,
        external_cf=external_cf,
        quantities=quantities,
        cost=cost,
    )


def linked_returns(snapshots: list[Snapshot]) -> list[tuple[date, float]]:
    """Daily time-weighted returns. External flow is assumed at the start of the day.

    Days with no capital after the flow are omitted. A full withdrawal is an
    external flow, not a -100% investment return.
    """
    linked: list[tuple[date, float]] = []
    for previous, current in zip(snapshots, snapshots[1:]):
        denominator = previous.value + current.external_cf
        if denominator <= 1e-8:
            continue
        linked.append((current.as_of, (current.value - denominator) / denominator))
    return linked


def time_weighted_return(returns: list[float]) -> float:
    growth = 1.0
    for value in returns:
        growth *= 1.0 + value
    return growth - 1.0


def annualized_return(total_return: float, start: date, end: date, periods: int = ANNUALIZATION_DAYS) -> float | None:
    days = (end - start).days
    if days <= 0:
        return None
    base = 1.0 + total_return
    if base <= 0:
        return None
    return base ** (periods / days) - 1.0


def sample_std(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(variance)


def daily_risk_free(rf_annual: float, periods: int = ANNUALIZATION_DAYS) -> float:
    return (1.0 + rf_annual) ** (1.0 / periods) - 1.0


def sharpe_ratio(returns: list[float], rf_annual: float, periods: int = ANNUALIZATION_DAYS) -> float | None:
    deviation = sample_std(returns)
    if deviation is None or deviation <= 1e-15:
        return None
    excess = sum(value - daily_risk_free(rf_annual, periods) for value in returns) / len(returns)
    return excess / deviation * math.sqrt(periods)


def volatility(returns: list[float], periods: int = ANNUALIZATION_DAYS) -> float | None:
    deviation = sample_std(returns)
    if deviation is None:
        return None
    return deviation * math.sqrt(periods)


def max_drawdown(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"max_drawdown": 0.0, "peak_index": None, "trough_index": None, "peak_value": None, "trough_value": None}
    peak = values[0]
    peak_index = 0
    worst = 0.0
    worst_peak = 0
    trough_index = 0
    for index, value in enumerate(values):
        if value > peak:
            peak = value
            peak_index = index
        drawdown = 0.0 if peak <= 1e-12 else value / peak - 1.0
        if drawdown < worst:
            worst = drawdown
            worst_peak = peak_index
            trough_index = index
    return {
        "max_drawdown": worst,
        "peak_index": worst_peak,
        "trough_index": trough_index,
        "peak_value": values[worst_peak],
        "trough_value": values[trough_index],
    }


def percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * quantile
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[int(position)]
    weight = position - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def historical_var(returns: list[float], level: float = 0.95) -> float | None:
    """One-period loss fraction at ``level``. A 2% VaR is returned as 0.02."""
    if not returns:
        return None
    tail = percentile(returns, 1.0 - level)
    if tail is None:
        return None
    return max(0.0, -tail)


def parametric_var(returns: list[float]) -> float | None:
    deviation = sample_std(returns)
    if deviation is None:
        return None
    return VAR_Z_95 * deviation


def beta_alpha(
    portfolio: list[float],
    benchmark: list[float],
    rf_annual: float,
    periods: int = ANNUALIZATION_DAYS,
) -> tuple[float | None, float | None]:
    count = len(portfolio)
    if count < 2 or count != len(benchmark):
        return None, None
    mean_portfolio = sum(portfolio) / count
    mean_benchmark = sum(benchmark) / count
    covariance = sum(
        (left - mean_portfolio) * (right - mean_benchmark) for left, right in zip(portfolio, benchmark)
    ) / (count - 1)
    variance = sum((value - mean_benchmark) ** 2 for value in benchmark) / (count - 1)
    if variance <= 1e-18:
        return None, None
    beta = covariance / variance
    risk_free = daily_risk_free(rf_annual, periods)
    alpha = (mean_portfolio - risk_free - beta * (mean_benchmark - risk_free)) * periods
    return beta, alpha


def xirr(flows: list[tuple[date, float]]) -> float | None:
    """Annual money-weighted return. Flows use investor sign: outflows negative."""
    if len(flows) < 2:
        return None
    amounts = [amount for _, amount in flows]
    if not any(amount > 1e-8 for amount in amounts) or not any(amount < -1e-8 for amount in amounts):
        return None
    origin = min(day for day, _ in flows)

    def net_present_value(rate: float) -> float:
        total = 0.0
        for day, amount in flows:
            years = (day - origin).days / 365.0
            total += amount / (1.0 + rate) ** years
        return total

    low, high = -0.9999, 5.0
    low_value, high_value = net_present_value(low), net_present_value(high)
    expands = 0
    while low_value * high_value > 0 and expands < 25:
        high = high * 2 + 1
        high_value = net_present_value(high)
        expands += 1
        if high > 1e6:
            return None
    if low_value * high_value > 0:
        return None
    for _ in range(80):
        mid = (low + high) / 2.0
        mid_value = net_present_value(mid)
        if abs(mid_value) < 1e-8:
            return mid
        if low_value * mid_value <= 0:
            high, high_value = mid, mid_value
        else:
            low, low_value = mid, mid_value
    return (low + high) / 2.0


def irr_cashflows(snapshots: list[Snapshot], events: list[TxEvent], start: date, end: date) -> list[tuple[date, float]]:
    grouped: dict[date, float] = {}

    def add(day: date, amount: float) -> None:
        grouped[day] = grouped.get(day, 0.0) + amount

    opening = snapshots[0].value if snapshots else 0.0
    if abs(opening) > 1e-6:
        add(snapshots[0].as_of, -opening)
    for event in events:
        if event.executed_on < start or event.executed_on > end:
            continue
        if event.type == "DEPOSIT":
            add(event.executed_on, -money(event.amount or 0))
        elif event.type == "WITHDRAWAL":
            add(event.executed_on, money(event.amount or 0))
    if snapshots:
        add(end, snapshots[-1].value)
    return [(day, amount) for day, amount in sorted(grouped.items()) if abs(amount) > 1e-8]


def sample_covariance(series: list[list[float]]) -> np.ndarray:
    data = np.asarray(series, dtype=float)
    if data.ndim != 2 or data.shape[1] < 2:
        raise ValueError("Need at least two observations")
    centered = data - data.mean(axis=1, keepdims=True)
    return (centered @ centered.T) / (data.shape[1] - 1)


def minimum_variance_weights(covariance: list[list[float]] | np.ndarray) -> list[float]:
    matrix = np.asarray(covariance, dtype=float)
    inverse = np.linalg.pinv(matrix)
    ones = np.ones(matrix.shape[0])
    raw = inverse @ ones
    total = float(raw.sum())
    if abs(total) < 1e-12:
        raise ValueError("Covariance is degenerate")
    return [float(value) for value in (raw / total)]


def frontier_weights(expected: list[float] | np.ndarray, covariance: list[list[float]] | np.ndarray, target: float) -> list[float]:
    """Fully invested mean-variance weights. Short sales are allowed."""
    mu = np.asarray(expected, dtype=float)
    matrix = np.asarray(covariance, dtype=float)
    inverse = np.linalg.pinv(matrix)
    ones = np.ones(len(mu))
    a_coef = float(ones @ inverse @ ones)
    b_coef = float(ones @ inverse @ mu)
    c_coef = float(mu @ inverse @ mu)
    determinant = a_coef * c_coef - b_coef * b_coef
    if abs(determinant) < 1e-14:
        raise ValueError("Expected returns and covariance are degenerate")
    lam_one = (c_coef - b_coef * target) / determinant
    lam_two = (a_coef * target - b_coef) / determinant
    weights = inverse @ (lam_one * ones + lam_two * mu)
    return [float(value) for value in weights]


def tangency_weights(
    expected: list[float] | np.ndarray,
    covariance: list[list[float]] | np.ndarray,
    risk_free: float,
) -> list[float]:
    mu = np.asarray(expected, dtype=float)
    matrix = np.asarray(covariance, dtype=float)
    raw = np.linalg.pinv(matrix) @ (mu - risk_free)
    total = float(raw.sum())
    if abs(total) < 1e-12:
        return minimum_variance_weights(matrix)
    return [float(value) for value in (raw / total)]


def portfolio_moments(weights: list[float] | np.ndarray, expected: list[float] | np.ndarray, covariance: list[list[float]] | np.ndarray) -> tuple[float, float]:
    vector = np.asarray(weights, dtype=float)
    mu = np.asarray(expected, dtype=float)
    matrix = np.asarray(covariance, dtype=float)
    variance = float(vector @ matrix @ vector)
    return float(vector @ mu), math.sqrt(max(variance, 0.0))


def asset_daily_returns(symbols: list[str], start: date, end: date, price_fn: PriceFn) -> list[list[float]]:
    if (end - start).days < 2:
        raise ValueError("Need a longer price window")
    history = {symbol: [] for symbol in symbols}
    day = start
    while day <= end:
        for symbol in symbols:
            history[symbol].append(price_fn(symbol, day))
        day += timedelta(days=1)
    returns = []
    for symbol in symbols:
        closes = history[symbol]
        returns.append([closes[index] / closes[index - 1] - 1.0 for index in range(1, len(closes))])
    return returns


def efficient_frontier(
    symbols: list[str],
    start: date,
    end: date,
    risk_free: float,
    price_fn: PriceFn,
    points: int = 21,
) -> dict:
    if len(symbols) < 2:
        raise ValueError("Need at least two symbols")
    if len(set(symbols)) != len(symbols):
        raise ValueError("Duplicate symbols")
    daily = asset_daily_returns(symbols, start, end, price_fn)
    means = np.array([sum(series) / len(series) for series in daily]) * ANNUALIZATION_DAYS
    covariance = sample_covariance(daily) * ANNUALIZATION_DAYS
    covariance = covariance + np.eye(len(symbols)) * 1e-10
    global_min = minimum_variance_weights(covariance)
    tangency = tangency_weights(means, covariance, risk_free)
    low = float(means.min())
    high = float(means.max())
    curve = []
    for target in np.linspace(low, high, points):
        weights = frontier_weights(means, covariance, float(target))
        expected, risk = portfolio_moments(weights, means, covariance)
        curve.append(_point(symbols, weights, expected, risk, risk_free, float(target)))
    asset_points = []
    for index, symbol in enumerate(symbols):
        risk = math.sqrt(max(float(covariance[index, index]), 0.0))
        asset_points.append(
            {
                "symbol": symbol,
                "expected_return": float(means[index]),
                "risk": risk,
                "sharpe": _sharpe(float(means[index]), risk, risk_free),
            }
        )
    gmv_return, gmv_risk = portfolio_moments(global_min, means, covariance)
    tan_return, tan_risk = portfolio_moments(tangency, means, covariance)
    return {
        "symbols": symbols,
        "risk_free_rate": risk_free,
        "annualization_days": ANNUALIZATION_DAYS,
        "method": "classical fully invested mean-variance; short sales allowed",
        "assets": asset_points,
        "curve": curve,
        "min_variance": _point(symbols, global_min, gmv_return, gmv_risk, risk_free, gmv_return),
        "max_sharpe": _point(symbols, tangency, tan_return, tan_risk, risk_free, tan_return),
    }


def _sharpe(expected: float, risk: float, risk_free: float) -> float | None:
    if risk <= 1e-12:
        return None
    return (expected - risk_free) / risk


def _point(symbols: list[str], weights: list[float], expected: float, risk: float, risk_free: float, target: float) -> dict:
    return {
        "target_return": target,
        "expected_return": expected,
        "risk": risk,
        "sharpe": _sharpe(expected, risk, risk_free),
        "weights": {symbol: weight for symbol, weight in zip(symbols, weights)},
        "short": any(weight < -1e-4 for weight in weights),
    }
