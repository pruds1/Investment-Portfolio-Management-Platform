"""Runtime settings loaded from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _as_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    database_url: str
    seed_demo: bool
    pbkdf2_iterations: int
    risk_free_rate: float
    annualization_days: int = 365

    @classmethod
    def from_env(cls) -> Settings:
        iterations = int(os.environ.get("PBKDF2_ITERATIONS", "120000"))
        iterations = max(1000, min(iterations, 1_000_000))
        return cls(
            database_url=os.environ.get("DATABASE_URL", "sqlite:///./data/portfolio.db"),
            seed_demo=_as_bool(os.environ.get("SEED_ON_STARTUP"), True),
            pbkdf2_iterations=iterations,
            risk_free_rate=float(os.environ.get("RISK_FREE_RATE", "0.04")),
        )
