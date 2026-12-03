"""Demo investor with two funded portfolios. All prices and cash flows are synthetic."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Portfolio, User
from app.schemas import PortfolioCreate, TransactionCreate
from app.services.accounts import create_user
from app.services.catalog import CATALOG
from app.services.portfolios import create_portfolio, holdings_as_of, post_transaction, require_portfolio
from app.services.prices import price_on
from app.models import Instrument

DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "demo-password"
DEMO_NAME = "Demo Investor"


def seed_instruments(db: Session) -> None:
    existing = set(db.scalars(select(Instrument.symbol)))
    for symbol, name, asset_class, sector in CATALOG:
        if symbol not in existing:
            db.add(Instrument(symbol=symbol, name=name, asset_class=asset_class, sector=sector))
    db.commit()


def seed_demo_data(db: Session, iterations: int, today: date | None = None) -> None:
    today = today or date.today()
    existing = db.scalar(select(User).where(User.email == DEMO_EMAIL))
    if existing is not None:
        count = db.scalar(select(func.count()).select_from(Portfolio).where(Portfolio.user_id == existing.id))
        if count:
            return
        user = existing
    else:
        user = create_user(db, DEMO_EMAIL, DEMO_NAME, DEMO_PASSWORD, iterations)

    balanced = create_portfolio(
        db,
        user,
        PortfolioCreate(name="Core Balanced", base_currency="USD", benchmark_symbol="SPY"),
    )
    growth = create_portfolio(
        db,
        user,
        PortfolioCreate(name="Equity Growth", base_currency="USD", benchmark_symbol="SPY"),
    )
    _fund_balanced(db, balanced, today)
    _fund_growth(db, growth, today)


def _buy(db: Session, portfolio: Portfolio, symbol: str, dollars: float, on: date, note: str) -> None:
    price = price_on(symbol, on)
    quantity = math_floor_shares(dollars / price)
    if quantity <= 0:
        return
    post_transaction(
        db,
        portfolio,
        TransactionCreate(
            type="BUY",
            executed_on=on,
            symbol=symbol,
            quantity=quantity,
            price=price,
            note=note,
        ),
    )


def _sell_fraction(db: Session, portfolio: Portfolio, symbol: str, fraction: float, on: date, note: str) -> None:
    detail = holdings_as_of(db, portfolio, on)
    held = next((row for row in detail["holdings"] if row["symbol"] == symbol), None)
    if held is None:
        return
    quantity = math_floor_shares(held["quantity"] * fraction)
    if quantity <= 0:
        return
    post_transaction(
        db,
        portfolio,
        TransactionCreate(
            type="SELL",
            executed_on=on,
            symbol=symbol,
            quantity=quantity,
            price=price_on(symbol, on),
            note=note,
        ),
    )


def _dividend(db: Session, portfolio: Portfolio, symbol: str, per_share: float, on: date) -> None:
    detail = holdings_as_of(db, portfolio, on)
    if not any(row["symbol"] == symbol and row["quantity"] > 0 for row in detail["holdings"]):
        return
    post_transaction(
        db,
        portfolio,
        TransactionCreate(
            type="DIVIDEND",
            executed_on=on,
            symbol=symbol,
            per_share=per_share,
            note="Quarterly distribution",
        ),
    )


def _fund_balanced(db: Session, portfolio: Portfolio, today: date) -> None:
    opened = today - timedelta(days=700)
    post_transaction(
        db,
        portfolio,
        TransactionCreate(type="DEPOSIT", executed_on=opened, amount=100000, note="Opening funding"),
    )
    _buy(db, portfolio, "VTI", 40000, opened, "Initial allocation")
    _buy(db, portfolio, "BND", 30000, opened, "Initial allocation")
    _buy(db, portfolio, "GLD", 12000, opened, "Initial allocation")
    for step in range(1, 8):
        paid = opened + timedelta(days=90 * step)
        if paid >= today:
            break
        _dividend(db, portfolio, "VTI", 0.9, paid)
        _dividend(db, portfolio, "BND", 0.65, paid)
    top_up = today - timedelta(days=180)
    if top_up > opened:
        post_transaction(
            db,
            portfolio,
            TransactionCreate(type="DEPOSIT", executed_on=top_up, amount=15000, note="Additional funding"),
        )
        _buy(db, portfolio, "VTI", 10000, top_up, "Reinvestment")
    trim = today - timedelta(days=45)
    if trim > opened:
        _sell_fraction(db, portfolio, "VTI", 0.15, trim, "Trim position")


def _fund_growth(db: Session, portfolio: Portfolio, today: date) -> None:
    opened = today - timedelta(days=560)
    post_transaction(
        db,
        portfolio,
        TransactionCreate(type="DEPOSIT", executed_on=opened, amount=50000, note="Opening funding"),
    )
    for symbol, dollars in (("AAPL", 12000), ("MSFT", 12000), ("NVDA", 12000), ("JPM", 8000)):
        _buy(db, portfolio, symbol, dollars, opened, "Initial allocation")
    for step in range(1, 7):
        paid = opened + timedelta(days=90 * step)
        if paid >= today:
            break
        _dividend(db, portfolio, "JPM", 1.1, paid)
    trim = today - timedelta(days=120)
    if trim > opened:
        _sell_fraction(db, portfolio, "NVDA", 0.2, trim, "Trim position")


def math_floor_shares(value: float) -> float:
    if value <= 0:
        return 0.0
    return int(value * 1000) / 1000.0


def owned_or_404(db: Session, user: User, portfolio_id: int) -> Portfolio:
    return require_portfolio(db, user, portfolio_id)
