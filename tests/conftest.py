from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def client(tmp_path):
    app = create_app(
        database_url=f"sqlite:///{tmp_path / 'portfolio.db'}",
        seed_demo=False,
        pbkdf2_iterations=2000,
    )
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def auth(client):
    created = client.post(
        "/api/users",
        json={"email": "ada@example.com", "name": "Ada", "password": "password123"},
    )
    assert created.status_code == 201, created.text
    logged = client.post("/api/login", json={"email": "ada@example.com", "password": "password123"})
    assert logged.status_code == 200, logged.text
    return client


def book(client, portfolio_id, **payload):
    response = client.post(f"/api/portfolios/{portfolio_id}/transactions", json=payload)
    return response


def new_portfolio(client, name="Primary"):
    response = client.post(
        "/api/portfolios",
        json={"name": name, "base_currency": "USD", "benchmark_symbol": "SPY"},
    )
    assert response.status_code == 201, response.text
    return response.json()
