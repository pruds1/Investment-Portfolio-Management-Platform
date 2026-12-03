"""Deterministic synthetic closes.

The market is open every calendar day. A symbol's path is a smooth function of
the ticker and the number of days since 2020-01-01, so the same call always
returns the same price and no network data is required.

These are not market prices and must not be used for trading decisions.
"""

from __future__ import annotations

import hashlib
import math
from datetime import date, timedelta

EPOCH = date(2020, 1, 1)


def _unit_floats(symbol: str, count: int) -> list[float]:
    digest = hashlib.sha256(symbol.strip().upper().encode("utf-8")).digest()
    values: list[float] = []
    counter = 0
    block = digest
    while len(values) < count:
        if counter:
            block = hashlib.sha256(digest + counter.to_bytes(2, "big")).digest()
        for offset in range(0, 32, 4):
            if len(values) >= count:
                break
            values.append(int.from_bytes(block[offset : offset + 4], "big") / 4294967295)
        counter += 1
    return values


def price_on(symbol: str, on: date) -> float:
    """Return the synthetic close for ``symbol`` on ``on``, rounded to 0.0001."""
    units = _unit_floats(symbol, 8)
    base = 12.0 + units[0] * 480.0
    drift = -0.04 + units[1] * 0.22
    amplitude_slow = 0.03 + units[2] * 0.12
    amplitude_fast = 0.015 + units[3] * 0.06
    phase_slow = units[4] * 2 * math.pi
    phase_fast = units[5] * 2 * math.pi
    frequency_slow = 0.6 + units[6] * 1.8
    frequency_fast = 3.0 + units[7] * 9.0
    years = (on - EPOCH).days / 365.0
    seasonal = amplitude_slow * math.sin(2 * math.pi * frequency_slow * years + phase_slow)
    seasonal += amplitude_fast * math.sin(2 * math.pi * frequency_fast * years + phase_fast)
    wiggle = 0.008 * math.sin((on - EPOCH).days * 0.9157 + phase_fast)
    value = math.exp(math.log(base) + drift * years + seasonal + wiggle)
    return round(value, 4)


def price_series(symbol: str, start: date, end: date) -> list[dict[str, object]]:
    if end < start:
        raise ValueError("end is before start")
    series = []
    day = start
    while day <= end:
        series.append({"date": day.isoformat(), "close": price_on(symbol, day)})
        day += timedelta(days=1)
    return series
