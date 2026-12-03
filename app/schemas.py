"""Request and response models."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str
    name: str
    password: str = Field(min_length=8, max_length=200)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    name: str
    created_at: datetime


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str
    password: str


class PortfolioCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    base_currency: str = "USD"
    benchmark_symbol: str = "SPY"


class PortfolioPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=80)
    base_currency: str | None = None
    benchmark_symbol: str | None = None


class TransactionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str
    executed_on: date
    symbol: str | None = None
    quantity: float | None = None
    price: float | None = None
    amount: float | None = None
    per_share: float | None = None
    fees: float = 0
    note: str | None = Field(default=None, max_length=500)


class RebalanceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    targets: dict[str, float]
    as_of: date | None = None
    execute: bool = False
