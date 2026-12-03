from datetime import date

from app.services.prices import price_on, price_series


def test_price_is_deterministic_and_positive():
    day = date(2024, 6, 3)
    apple = price_on("AAPL", day)
    assert apple == price_on("aapl", day)
    assert apple > 1
    assert apple != price_on("MSFT", day)
    assert price_on("AAPL", date(2024, 1, 2)) != price_on("AAPL", date(2024, 8, 2))


def test_price_series_covers_each_calendar_day():
    series = price_series("SPY", date(2024, 1, 1), date(2024, 1, 10))
    assert len(series) == 10
    assert series[0]["date"] == "2024-01-01"
    assert all(point["close"] > 0 for point in series)
