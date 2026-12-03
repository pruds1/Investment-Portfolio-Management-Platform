from datetime import date

import pytest

from app.services.ledger import Ledger, TxEvent, apply_event, replay
from app.services.rebalance import propose_rebalance


def test_buy_sell_and_dividend_update_cash_and_average_cost():
    state = Ledger()
    apply_event(state, TxEvent("DEPOSIT", date(2024, 1, 1), amount=1000))
    apply_event(state, TxEvent("BUY", date(2024, 1, 2), symbol="AAPL", quantity=10, price=50, fees=1))
    assert state.cash == pytest.approx(499)
    assert state.quantity["AAPL"] == pytest.approx(10)
    assert state.cost["AAPL"] / state.quantity["AAPL"] == pytest.approx(50.1)
    apply_event(state, TxEvent("DIVIDEND", date(2024, 3, 1), symbol="AAPL", amount=20))
    assert state.cash == pytest.approx(519)
    result = apply_event(state, TxEvent("SELL", date(2024, 4, 1), symbol="AAPL", quantity=4, price=60, fees=1))
    assert state.quantity["AAPL"] == pytest.approx(6)
    assert state.cash == pytest.approx(758)
    assert result.realized_pnl == pytest.approx(239 - 50.1 * 4)
    assert state.cost["AAPL"] / state.quantity["AAPL"] == pytest.approx(50.1)


def test_insufficient_cash_and_shares_are_rejected():
    state = Ledger()
    apply_event(state, TxEvent("DEPOSIT", date(2024, 1, 1), amount=100))
    with pytest.raises(ValueError, match="Insufficient cash"):
        apply_event(state, TxEvent("BUY", date(2024, 1, 2), symbol="AAPL", quantity=10, price=50))
    apply_event(state, TxEvent("BUY", date(2024, 1, 2), symbol="AAPL", quantity=1, price=50))
    with pytest.raises(ValueError, match="Insufficient shares"):
        apply_event(state, TxEvent("SELL", date(2024, 1, 3), symbol="AAPL", quantity=2, price=55))
    with pytest.raises(ValueError, match="dividend"):
        apply_event(state, TxEvent("DIVIDEND", date(2024, 1, 3), symbol="MSFT", amount=5))


def test_replay_is_order_independent_of_input_sequence():
    first = TxEvent("DEPOSIT", date(2024, 1, 1), sequence=2, amount=500)
    second = TxEvent("DEPOSIT", date(2024, 1, 3), sequence=1, amount=25)
    assert replay([second, first]).cash == pytest.approx(525)


def test_rebalance_moves_a_sixty_forty_book_to_equal_weight():
    proposal = propose_rebalance(
        {"AAPL": 6, "MSFT": 4},
        {"AAPL": 10, "MSFT": 10},
        0,
        {"AAPL": 0.5, "MSFT": 0.5},
        date(2024, 6, 1),
    )
    trades = {(trade["symbol"], trade["side"]): trade for trade in proposal["trades"]}
    assert trades[("AAPL", "SELL")]["quantity"] == pytest.approx(1)
    assert trades[("MSFT", "BUY")]["quantity"] == pytest.approx(1)
    assert proposal["total_value"] == pytest.approx(100)
    assert proposal["target_cash_weight"] == pytest.approx(0)


def test_rebalance_rejects_weights_above_one():
    with pytest.raises(ValueError, match="at most 1"):
        propose_rebalance({"AAPL": 1}, {"AAPL": 10}, 0, {"AAPL": 0.8, "MSFT": 0.4}, date(2024, 6, 1))
