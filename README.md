# Investment Portfolio Management Platform

A single-user-aware portfolio ledger and analytics desk. Investors deposit cash, buy and sell catalogued instruments, and book dividends. Performance statistics are computed from that blotter and a deterministic synthetic price model. Nothing here is a market data feed, a broker, or investment advice.

The dashboard is a React application built with Vite and Chart.js. FastAPI serves the built files and the JSON API. Node was installed from the official nodejs.org tarball into a gitignored `.tools/` directory because the machine’s Homebrew Node installation was not usable. The repository still contains the React source, a production build under `app/static/ui`, and a Docker stage that rebuilds the UI.

## Architecture

```mermaid
flowchart TD
  subgraph client [Browser]
    UI[React portfolio desk]
  end
  subgraph api [FastAPI]
    Auth[Session auth]
    Ledger[Transaction ledger]
    Report[Analytics]
  end
  UI --> Auth
  UI --> Ledger
  UI --> Report
  Ledger --> DB[(SQLite)]
  Report --> DB
  Report --> Prices[Deterministic price model]
  Ledger --> Prices
```

```mermaid
sequenceDiagram
  participant U as Investor
  participant API as FastAPI
  participant L as Ledger
  participant P as Price model
  U->>API: POST buy
  API->>P: synthetic close when price is omitted
  API->>L: replay history plus the new trade
  L-->>API: cash, positions, realized P and L
  API->>API: persist transaction and holdings
  API-->>U: filled transaction
```

```mermaid
flowchart LR
  Tx[Transactions] --> Snap[Daily snapshots]
  Prices[Synthetic closes] --> Snap
  Snap --> TWR[Time-weighted return]
  Snap --> Risk[Volatility, Sharpe, drawdown, VaR]
  Tx --> IRR[Money-weighted IRR]
  Snap --> Beta[Beta and alpha versus benchmark]
  Prices --> Frontier[Mean-variance frontier]
  Holdings[Current weights] --> Rebalance[Rebalance trades]
```

## Analytics

The synthetic market prints a close on every calendar day, so returns are annualized with **365**, not 252.

External cash flows are deposits and withdrawals only. Buys, sells, and dividends stay inside the portfolio. Dividends raise cash, so they are part of performance. Valuation uses the synthetic close. A stored trade price is the execution price and can differ from that close when you override it.

Daily time-weighted return assumes the external flow occurs at the start of the day:

```text
r_t = (V_t - V_{t-1} - CF_t) / (V_{t-1} + CF_t)
TWR = product(1 + r_t) - 1
```

A day with no capital after the flow is omitted. Withdrawing the entire balance is an external flow, not a −100% investment return.

IRR is the annual rate that sets the net present value of investor cash flows to zero. Opening value, when the window starts after inception, is treated as a purchase. Ending value is treated as a liquidation. Deposits are negative and withdrawals are positive. The solver is bisection on a 365-day year.

Volatility is the sample standard deviation of daily TWR returns, times `sqrt(365)`. Sharpe subtracts the daily risk-free rate implied by the annual rate (default 4%) before that scaling. Max drawdown is the worst peak-to-trough decline of portfolio value.

One-day 95% VaR is reported two ways. Historical VaR is the loss implied by the empirical 5th percentile of daily returns. Parametric VaR is `1.64485` times the daily sample standard deviation. Dollar VaR multiplies the fraction by current value.

Beta is `cov(portfolio, benchmark) / var(benchmark)` on aligned daily returns. Alpha is the annualized Jensen residual using the same daily risk-free rate. The benchmark is the portfolio’s symbol (default `SPY`) and is a price series, not a total-return index.

The efficient frontier is the classical fully invested mean-variance curve. Expected returns are the historical daily mean times 365. Covariance is the sample covariance times 365. Short sales are allowed, so a weight can be negative. The curve also marks the global minimum-variance portfolio and the maximum-Sharpe tangency portfolio.

Rebalancing proposes buys and sells that move current weights to the requested targets. Weight that is not assigned remains cash. The preview can be executed; sells are booked before buys at that day’s synthetic close.

## Run locally

This environment’s `/usr/bin/python3` is not a usable interpreter. Install [uv](https://github.com/astral-sh/uv/releases) and a real CPython, then sync the project. A checked-in `Makefile` points at a uv-managed CPython kept under `.tools/python` when you install it there.

```bash
export UV_PYTHON_INSTALL_DIR="$PWD/.tools/python"
export UV_CACHE_DIR="$PWD/.tools/uv-cache"
uv python install 3.12
uv sync --extra dev
uv run pytest
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 . Interactive API docs are at http://127.0.0.1:8000/docs .

On startup the app creates `data/portfolio.db`, loads the instrument catalog, and seeds a demo investor unless `SEED_ON_STARTUP=0`.

| | |
| --- | --- |
| Email | `demo@example.com` |
| Password | `demo-password` |

The demo has two books, Core Balanced and Equity Growth, with deposits, buys, dividends, and a trim spread over the last two years.

To rebuild the dashboard:

```bash
cd frontend
npm ci
npm run build
```

`npm run dev` serves the UI at http://127.0.0.1:5173 and proxies `/api` to port 8000.

## Docker

Docker is not required to develop or test. The image builds the React desk, installs Python dependencies with uv, and keeps the SQLite file on a volume.

```bash
docker compose up --build
```

The service listens on port 8000.

## Tests and CI

```bash
uv run pytest
```

GitHub Actions installs Python 3.12, runs `pytest`, and builds the frontend with Node 22.

## API sketch

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/users` | Register |
| POST | `/api/login` | Session cookie and bearer token |
| GET | `/api/portfolios` | Books and current value |
| POST | `/api/portfolios/{id}/transactions` | Deposit, withdraw, buy, sell, dividend |
| GET | `/api/portfolios/{id}/holdings` | Positions as of a date |
| GET | `/api/portfolios/{id}/analytics` | TWR, IRR, risk, allocation, value series |
| GET | `/api/portfolios/{id}/frontier` | Mean-variance frontier |
| POST | `/api/portfolios/{id}/rebalance` | Preview or execute target weights |
| GET | `/api/prices/{symbol}` | One close, or `start` and `end` |

Buy and sell prices are optional. When omitted, the fill is the synthetic close on the trade date. Dividends accept either `amount` or `per_share`.

## Synthetic prices

`price_on(symbol, date)` is a smooth function of the upper-cased ticker and the number of days since 2020-01-01. The same call always returns the same close. The path mixes a log drift with two sine waves and a small daily wiggle. It is not a random walk and it is not historical market data.

The tradable catalog is SPY, VTI, BND, GLD, AAPL, MSFT, NVDA, AMZN, GOOGL, JPM, JNJ, and XOM. The price function can quote any other symbol, but the ledger rejects unknown tickers.

## Project layout

```text
app/            FastAPI, SQLAlchemy models, ledger, analytics, seed
frontend/       React + Vite dashboard
app/static/ui   Built dashboard served by FastAPI
tests/          Ledger math and API tests
```

Cash is stored to the cent. Share quantities are stored to six decimals. Positions in the `holdings` table are the booked book after every transaction. Point-in-time value, performance, and as-of holdings are replayed from the blotter.

## License

MIT. See [LICENSE](LICENSE).
