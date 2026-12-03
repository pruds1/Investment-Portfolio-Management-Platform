from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import create_app
from app.models import Holding


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_register_login_me_and_logout(client):
    rejected = client.post("/api/users", json={"email": "a@example.com", "name": "A", "password": "short"})
    assert rejected.status_code == 422
    created = client.post("/api/users", json={"email": "Ada@Example.com", "name": "Ada", "password": "password123"})
    assert created.status_code == 201
    assert created.json()["email"] == "ada@example.com"
    duplicate = client.post("/api/users", json={"email": "ada@example.com", "name": "Ada", "password": "password123"})
    assert duplicate.status_code == 409
    bad = client.post("/api/login", json={"email": "ada@example.com", "password": "nope-nope"})
    assert bad.status_code == 401
    logged = client.post("/api/login", json={"email": "ada@example.com", "password": "password123"})
    assert logged.status_code == 200
    assert "session" in logged.headers["set-cookie"]
    assert client.get("/api/me").json()["name"] == "Ada"
    assert client.post("/api/logout").status_code == 204
    assert client.get("/api/me").status_code == 401


def test_bearer_token_authenticates_without_cookie(client):
    client.post("/api/users", json={"email": "bea@example.com", "name": "Bea", "password": "password123"})
    logged = client.post("/api/login", json={"email": "bea@example.com", "password": "password123"})
    token = logged.json()["access_token"]
    client.cookies.clear()
    response = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["email"] == "bea@example.com"


def test_cash_portfolio_has_zero_excess_performance(auth):
    portfolio = auth.post("/api/portfolios", json={"name": "Cash", "benchmark_symbol": "SPY"}).json()
    booked = auth.post(
        f"/api/portfolios/{portfolio['id']}/transactions",
        json={"type": "DEPOSIT", "executed_on": "2024-01-01", "amount": 1000},
    )
    assert booked.status_code == 201
    report = auth.get(
        f"/api/portfolios/{portfolio['id']}/analytics",
        params={"start": "2024-01-01", "end": "2024-04-01", "rf": 0.04},
    )
    assert report.status_code == 200, report.text
    body = report.json()
    assert body["current_value"] == pytest.approx(1000)
    assert body["cash"] == pytest.approx(1000)
    assert body["twr"] == pytest.approx(0, abs=1e-9)
    assert body["irr"] == pytest.approx(0, abs=1e-6)
    assert body["volatility"] == pytest.approx(0, abs=1e-9)
    assert body["max_drawdown"] == pytest.approx(0, abs=1e-9)
    assert body["sharpe"] is None
    assert body["beta"] == pytest.approx(0, abs=1e-9)
    assert body["var_95_historical"] == pytest.approx(0, abs=1e-12)
    assert len(body["series"]) == (date(2024, 4, 1) - date(2023, 12, 31)).days + 1


def test_trades_update_holdings_cash_and_realized_pnl(auth):
    portfolio_id = auth.post("/api/portfolios", json={"name": "Trades"}).json()["id"]
    assert auth.post(
        f"/api/portfolios/{portfolio_id}/transactions",
        json={"type": "DEPOSIT", "executed_on": "2024-06-03", "amount": 1000, "note": "Wire"},
    ).status_code == 201
    quote = auth.get("/api/prices/AAPL", params={"on": "2024-06-03"}).json()["close"]
    bought = auth.post(
        f"/api/portfolios/{portfolio_id}/transactions",
        json={"type": "BUY", "executed_on": "2024-06-03", "symbol": "aapl", "quantity": 10, "price": 50},
    )
    assert bought.status_code == 201, bought.text
    assert bought.json()["symbol"] == "AAPL"
    sold = auth.post(
        f"/api/portfolios/{portfolio_id}/transactions",
        json={"type": "SELL", "executed_on": "2024-06-10", "symbol": "AAPL", "quantity": 4, "price": 60},
    )
    assert sold.status_code == 201, sold.text
    assert sold.json()["realized_pnl"] == pytest.approx(40)
    dividend = auth.post(
        f"/api/portfolios/{portfolio_id}/transactions",
        json={"type": "DIVIDEND", "executed_on": "2024-06-12", "symbol": "AAPL", "per_share": 1},
    )
    assert dividend.status_code == 201, dividend.text
    assert dividend.json()["amount"] == pytest.approx(6)
    holdings = auth.get(f"/api/portfolios/{portfolio_id}/holdings", params={"as_of": "2024-06-12"}).json()
    assert holdings["cash"] == pytest.approx(1000 - 500 + 240 + 6)
    apple = holdings["holdings"][0]
    assert apple["quantity"] == pytest.approx(6)
    assert apple["avg_cost"] == pytest.approx(50)
    assert apple["price"] == pytest.approx(quote) or apple["price"] > 0
    refused = auth.post(
        f"/api/portfolios/{portfolio_id}/transactions",
        json={"type": "BUY", "executed_on": "2024-06-13", "symbol": "MSFT", "quantity": 100, "price": 50},
    )
    assert refused.status_code == 400
    short = auth.post(
        f"/api/portfolios/{portfolio_id}/transactions",
        json={"type": "SELL", "executed_on": "2024-06-13", "symbol": "AAPL", "quantity": 20, "price": 10},
    )
    assert short.status_code == 400
    unknown = auth.post(
        f"/api/portfolios/{portfolio_id}/transactions",
        json={"type": "BUY", "executed_on": "2024-06-13", "symbol": "NOPE", "quantity": 1, "price": 10},
    )
    assert unknown.status_code == 400
    session = auth.app.state.SessionLocal()
    try:
        stored = session.scalars(select(Holding).where(Holding.portfolio_id == portfolio_id)).all()
    finally:
        session.close()
    assert len(stored) == 1
    assert stored[0].quantity == pytest.approx(6)


def test_portfolios_are_private(auth, client):
    portfolio_id = auth.post("/api/portfolios", json={"name": "Secret"}).json()["id"]
    other = client.post("/api/users", json={"email": "cam@example.com", "name": "Cam", "password": "password123"})
    assert other.status_code == 201
    client.post("/api/login", json={"email": "cam@example.com", "password": "password123"})
    assert client.get(f"/api/portfolios/{portfolio_id}").status_code == 404
    assert client.get(f"/api/portfolios/{portfolio_id}/analytics").status_code == 404


def test_rebalance_execution_approaches_target_weights(auth):
    portfolio_id = auth.post("/api/portfolios", json={"name": "Mix"}).json()["id"]
    day = "2024-06-03"
    auth.post(
        f"/api/portfolios/{portfolio_id}/transactions",
        json={"type": "DEPOSIT", "executed_on": day, "amount": 20000},
    )
    for symbol in ("AAPL", "MSFT"):
        price = auth.get(f"/api/prices/{symbol}", params={"on": day}).json()["close"]
        response = auth.post(
            f"/api/portfolios/{portfolio_id}/transactions",
            json={"type": "BUY", "executed_on": day, "symbol": symbol, "quantity": 10, "price": price},
        )
        assert response.status_code == 201, response.text
    moved = auth.post(
        f"/api/portfolios/{portfolio_id}/rebalance",
        json={"targets": {"AAPL": 0.5, "MSFT": 0.5}, "as_of": day, "execute": True},
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["executed"] is True
    assert moved.json()["transaction_ids"]
    holdings = auth.get(f"/api/portfolios/{portfolio_id}/holdings", params={"as_of": day}).json()
    weights = {row["symbol"]: row["weight"] for row in holdings["holdings"]}
    assert weights["AAPL"] == pytest.approx(0.5, abs=0.02)
    assert weights["MSFT"] == pytest.approx(0.5, abs=0.02)


def test_frontier_endpoint(auth):
    portfolio_id = auth.post("/api/portfolios", json={"name": "Frontier"}).json()["id"]
    report = auth.get(
        f"/api/portfolios/{portfolio_id}/frontier",
        params={"symbols": "AAPL,MSFT,BND", "start": "2024-01-01", "end": "2024-06-01", "rf": 0.04},
    )
    assert report.status_code == 200, report.text
    body = report.json()
    assert len(body["curve"]) >= 5
    assert {asset["symbol"] for asset in body["assets"]} == {"AAPL", "MSFT", "BND"}
    assert "min_variance" in body and "max_sharpe" in body


def test_price_history_and_patch(auth):
    series = auth.get("/api/prices/SPY", params={"start": "2024-05-01", "end": "2024-05-03"})
    assert series.status_code == 200
    assert len(series.json()["series"]) == 3
    portfolio = auth.post("/api/portfolios", json={"name": "Old"}).json()
    patched = auth.patch(
        f"/api/portfolios/{portfolio['id']}",
        json={"name": "Renamed", "benchmark_symbol": "VTI"},
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Renamed"
    assert patched.json()["benchmark_symbol"] == "VTI"


def test_demo_seed_builds_two_live_portfolios(tmp_path):
    app = create_app(
        database_url=f"sqlite:///{tmp_path / 'seed.db'}",
        seed_demo=True,
        pbkdf2_iterations=2000,
    )
    with TestClient(app) as client:
        logged = client.post("/api/login", json={"email": "demo@example.com", "password": "demo-password"})
        assert logged.status_code == 200, logged.text
        portfolios = client.get("/api/portfolios").json()
        assert {row["name"] for row in portfolios} == {"Core Balanced", "Equity Growth"}
        assert all(row["market_value"] > 1000 for row in portfolios)
        sample = portfolios[0]
        report = client.get(f"/api/portfolios/{sample['id']}/analytics")
        assert report.status_code == 200, report.text
        body = report.json()
        assert body["observations"] > 100
        assert body["twr"] is not None
        assert len(body["allocation"]) >= 2
        frontier = client.get(f"/api/portfolios/{sample['id']}/frontier")
        assert frontier.status_code == 200, frontier.text
        assert frontier.json()["curve"]
