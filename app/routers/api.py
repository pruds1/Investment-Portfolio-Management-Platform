"""HTTP API."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import get_current_user, get_db
from app.models import Instrument, Portfolio, Transaction, User
from app.schemas import LoginIn, PortfolioCreate, PortfolioPatch, RebalanceIn, TransactionCreate, UserCreate, UserOut
from app.services.accounts import authenticate, create_user, revoke_token
from app.services.portfolios import (
    create_portfolio,
    frontier_report,
    holdings_as_of,
    list_transactions,
    performance_report,
    portfolio_summary,
    post_transaction,
    rebalance,
    require_portfolio,
    update_portfolio,
)
from app.services.prices import price_on, price_series

router = APIRouter()


def _user_out(user: User) -> dict:
    return {"id": user.id, "email": user.email, "name": user.name, "created_at": user.created_at.isoformat()}


def _tx_out(row: Transaction) -> dict:
    return {
        "id": row.id,
        "portfolio_id": row.portfolio_id,
        "type": row.type,
        "symbol": row.symbol,
        "quantity": row.quantity,
        "price": row.price,
        "amount": row.amount,
        "fees": row.fees,
        "realized_pnl": row.realized_pnl,
        "executed_on": row.executed_on.isoformat(),
        "note": row.note,
        "created_at": row.created_at.isoformat(),
    }


@router.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@router.post("/api/users", response_model=UserOut, status_code=201)
def register(payload: UserCreate, request: Request, db: Session = Depends(get_db)):
    try:
        return create_user(db, payload.email, payload.name, payload.password, request.app.state.settings.pbkdf2_iterations)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/login")
def login(payload: LoginIn, response: Response, db: Session = Depends(get_db)):
    token, user = authenticate(db, payload.email, payload.password)
    response.set_cookie("session", token, httponly=True, samesite="lax", path="/")
    return {"access_token": token, "token_type": "bearer", "user": _user_out(user)}


@router.post("/api/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    revoke_token(db, request.state.token)
    response.delete_cookie("session", path="/")
    return None


@router.get("/api/me")
def me(user: User = Depends(get_current_user)):
    return _user_out(user)


@router.get("/api/instruments")
def instruments(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    rows = db.scalars(select(Instrument).order_by(Instrument.symbol))
    return [
        {"symbol": row.symbol, "name": row.name, "asset_class": row.asset_class, "sector": row.sector}
        for row in rows
    ]


@router.get("/api/prices/{symbol}")
def prices(
    symbol: str,
    on: date | None = None,
    start: date | None = None,
    end: date | None = None,
    _: User = Depends(get_current_user),
):
    ticker = symbol.strip().upper()
    if not ticker or len(ticker) > 16:
        raise HTTPException(status_code=400, detail="Invalid symbol")
    if start is not None or end is not None:
        if start is None or end is None:
            raise HTTPException(status_code=400, detail="Provide both start and end")
        if end < start:
            raise HTTPException(status_code=400, detail="end is before start")
        if (end - start).days > 4000:
            raise HTTPException(status_code=400, detail="Range too large")
        return {"symbol": ticker, "series": price_series(ticker, start, end)}
    day = on or date.today()
    return {"symbol": ticker, "date": day.isoformat(), "close": price_on(ticker, day)}


@router.post("/api/portfolios", status_code=201)
def create_portfolio_route(
    payload: PortfolioCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    portfolio = create_portfolio(db, user, payload)
    return portfolio_summary(db, portfolio, date.today())


@router.get("/api/portfolios")
def list_portfolios(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.scalars(select(Portfolio).where(Portfolio.user_id == user.id).order_by(Portfolio.id))
    return [portfolio_summary(db, portfolio, date.today()) for portfolio in rows]


@router.get("/api/portfolios/{portfolio_id}")
def get_portfolio(
    portfolio_id: int,
    as_of: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    portfolio = require_portfolio(db, user, portfolio_id)
    return portfolio_summary(db, portfolio, as_of or date.today())


@router.patch("/api/portfolios/{portfolio_id}")
def patch_portfolio(
    portfolio_id: int,
    payload: PortfolioPatch,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    portfolio = require_portfolio(db, user, portfolio_id)
    update_portfolio(db, portfolio, payload)
    return portfolio_summary(db, portfolio, date.today())


@router.get("/api/portfolios/{portfolio_id}/holdings")
def get_holdings(
    portfolio_id: int,
    as_of: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    portfolio = require_portfolio(db, user, portfolio_id)
    return holdings_as_of(db, portfolio, as_of or date.today())


@router.get("/api/portfolios/{portfolio_id}/transactions")
def get_transactions(
    portfolio_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    portfolio = require_portfolio(db, user, portfolio_id)
    return [_tx_out(row) for row in list_transactions(db, portfolio)]


@router.post("/api/portfolios/{portfolio_id}/transactions", status_code=201)
def create_transaction(
    portfolio_id: int,
    payload: TransactionCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    portfolio = require_portfolio(db, user, portfolio_id)
    return _tx_out(post_transaction(db, portfolio, payload))


@router.get("/api/portfolios/{portfolio_id}/analytics")
def analytics(
    portfolio_id: int,
    request: Request,
    start: date | None = None,
    end: date | None = None,
    rf: float | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    portfolio = require_portfolio(db, user, portfolio_id)
    risk_free = request.app.state.settings.risk_free_rate if rf is None else rf
    return performance_report(db, portfolio, start, end or date.today(), risk_free)


@router.get("/api/portfolios/{portfolio_id}/frontier")
def frontier(
    portfolio_id: int,
    request: Request,
    start: date | None = None,
    end: date | None = None,
    rf: float | None = None,
    symbols: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    portfolio = require_portfolio(db, user, portfolio_id)
    risk_free = request.app.state.settings.risk_free_rate if rf is None else rf
    requested = [part for part in symbols.split(",")] if symbols else None
    return frontier_report(db, portfolio, start, end or date.today(), risk_free, requested)


@router.post("/api/portfolios/{portfolio_id}/rebalance")
def rebalance_route(
    portfolio_id: int,
    payload: RebalanceIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    portfolio = require_portfolio(db, user, portfolio_id)
    return rebalance(db, portfolio, payload.targets, payload.as_of or date.today(), payload.execute)
