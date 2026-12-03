"""Reference instruments the ledger is allowed to trade."""

from __future__ import annotations

CATALOG: tuple[tuple[str, str, str, str], ...] = (
    ("SPY", "S&P 500 Tracker", "etf", "Broad Market"),
    ("VTI", "Total US Market", "etf", "Broad Market"),
    ("BND", "US Aggregate Bonds", "bond_etf", "Fixed Income"),
    ("GLD", "Gold Trust", "commodity_etf", "Commodities"),
    ("AAPL", "Apple Inc.", "equity", "Technology"),
    ("MSFT", "Microsoft Corp.", "equity", "Technology"),
    ("NVDA", "NVIDIA Corp.", "equity", "Technology"),
    ("AMZN", "Amazon.com Inc.", "equity", "Consumer"),
    ("GOOGL", "Alphabet Inc.", "equity", "Communication"),
    ("JPM", "JPMorgan Chase", "equity", "Financials"),
    ("JNJ", "Johnson & Johnson", "equity", "Health Care"),
    ("XOM", "Exxon Mobil", "equity", "Energy"),
)

DEFAULT_FRONTIER = ("VTI", "BND", "GLD", "SPY")
