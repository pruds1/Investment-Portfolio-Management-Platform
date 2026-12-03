import { useEffect, useMemo, useRef, useState } from "react";
import Chart from "chart.js/auto";
import { api } from "./api";
import { money, pct, shares, shiftISO, todayISO } from "./format";

const PALETTE = ["#7c2430", "#1c5e66", "#9a5a2a", "#1b6a46", "#3f4c6b", "#8a6a2f", "#6b3f55", "#4d6748"];

function useChart(build, deps) {
  const canvas = useRef(null);
  useEffect(() => {
    if (!canvas.current) return undefined;
    const chart = new Chart(canvas.current, build());
    return () => chart.destroy();
  }, deps);
  return canvas;
}

function tone(value) {
  if (value === null || value === undefined || Number.isNaN(value)) return "";
  return value >= 0 ? "positive" : "negative";
}

export default function App() {
  const [user, setUser] = useState(undefined);
  useEffect(() => {
    api.me().then(setUser).catch(() => setUser(null));
  }, []);
  if (user === undefined) return <div className="boot">Opening the desk…</div>;
  if (!user) return <Auth onSuccess={setUser} />;
  return <Desk user={user} onLogout={() => setUser(null)} />;
}

function Auth({ onSuccess }) {
  const [mode, setMode] = useState("login");
  const [email, setEmail] = useState("demo@example.com");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("demo-password");
  const [error, setError] = useState("");

  async function submit(event) {
    event.preventDefault();
    setError("");
    try {
      if (mode === "register") {
        await api.register(email, name, password);
      }
      const session = await api.login(email, password);
      onSuccess(session.user);
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <div className="auth-wrap">
      <form className="auth-card" onSubmit={submit}>
        <p className="nav-label">Synthetic market</p>
        <h1 className="mark">Portfolio Desk</h1>
        <p className="lede">A private ledger for deposits, trades, dividends, and the statistics that follow them.</p>
        {error ? <p className="banner">{error}</p> : null}
        <div className="stack">
          <label>
            Email
            <input value={email} onChange={(event) => setEmail(event.target.value)} type="email" required />
          </label>
          {mode === "register" ? (
            <label>
              Name
              <input value={name} onChange={(event) => setName(event.target.value)} required />
            </label>
          ) : null}
          <label>
            Password
            <input value={password} onChange={(event) => setPassword(event.target.value)} type="password" required />
          </label>
          <button className="primary" type="submit">{mode === "register" ? "Create account" : "Enter"}</button>
          <button
            className="ghost"
            type="button"
            onClick={() => setMode(mode === "register" ? "login" : "register")}
          >
            {mode === "register" ? "Use an existing account" : "Open a new account"}
          </button>
        </div>
        <p className="disclaimer">Prices are a deterministic synthetic model. This desk is not a broker and not investment advice.</p>
      </form>
    </div>
  );
}

function Desk({ user, onLogout }) {
  const [portfolios, setPortfolios] = useState([]);
  const [selected, setSelected] = useState(null);
  const [instruments, setInstruments] = useState([]);
  const [preset, setPreset] = useState("all");
  const [end, setEnd] = useState(todayISO());
  const [error, setError] = useState("");
  const [name, setName] = useState("");

  async function refresh(preferredId) {
    const rows = await api.portfolios();
    setPortfolios(rows);
    const next = rows.find((row) => row.id === (preferredId ?? selected)) || rows[0] || null;
    setSelected(next ? next.id : null);
  }

  useEffect(() => {
    Promise.all([api.portfolios(), api.instruments()])
      .then(([rows, book]) => {
        setPortfolios(rows);
        setInstruments(book);
        if (rows[0]) setSelected(rows[0].id);
      })
      .catch((err) => setError(err.message));
  }, []);

  const portfolio = portfolios.find((row) => row.id === selected) || null;
  const start = preset === "1y" ? shiftISO(end, -365) : preset === "ytd" ? `${end.slice(0, 4)}-01-01` : null;

  async function createPortfolio(event) {
    event.preventDefault();
    setError("");
    try {
      const created = await api.createPortfolio({ name, benchmark_symbol: "SPY" });
      setName("");
      await refresh(created.id);
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <div className="shell">
      <aside className="sidebar">
        <div>
          <div className="mark">Portfolio Desk</div>
          <p>{user.name}</p>
        </div>
        <div>
          <div className="nav-label">Books</div>
          <div className="portfolio-list">
            {portfolios.map((row) => (
              <button key={row.id} className={row.id === selected ? "active" : ""} type="button" onClick={() => setSelected(row.id)}>
                {row.name}
                <small>{money(row.market_value)}</small>
              </button>
            ))}
          </div>
        </div>
        <form className="stack" onSubmit={createPortfolio}>
          <label>
            New book
            <input value={name} onChange={(event) => setName(event.target.value)} placeholder="Name" required />
          </label>
          <button className="primary" type="submit">Add portfolio</button>
        </form>
        <div className="sidebar-foot">
          <p>Synthetic closes only. Not a solicitation and not investment advice.</p>
          <button className="text-button" type="button" onClick={async () => { await api.logout(); onLogout(); }}>Sign out</button>
        </div>
      </aside>
      <main className="main">
        {error ? <p className="banner">{error}</p> : null}
        {portfolio ? (
          <Book
            portfolio={portfolio}
            instruments={instruments}
            preset={preset}
            setPreset={setPreset}
            start={start}
            end={end}
            onChanged={() => refresh(portfolio.id).catch((err) => setError(err.message))}
          />
        ) : (
          <section className="panel">
            <h2 className="mark">No books yet</h2>
            <p className="lede">Add a portfolio, fund it with a deposit, then buy from the instrument list.</p>
          </section>
        )}
      </main>
    </div>
  );
}

function Book({ portfolio, instruments, preset, setPreset, start, end, onChanged }) {
  const [report, setReport] = useState(null);
  const [frontier, setFrontier] = useState(null);
  const [transactions, setTransactions] = useState([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancel = false;
    const params = new URLSearchParams({ end });
    if (start) params.set("start", start);
    setError("");
    Promise.all([
      api.analytics(portfolio.id, params.toString()),
      api.frontier(portfolio.id, params.toString()),
      api.transactions(portfolio.id),
    ])
      .then(([analytics, curve, blotter]) => {
        if (cancel) return;
        setReport(analytics);
        setFrontier(curve);
        setTransactions(blotter);
      })
      .catch((err) => {
        if (!cancel) setError(err.message);
      });
    return () => {
      cancel = true;
    };
  }, [portfolio.id, start, end]);

  if (!report) return <p>{error || "Marking the book…"}</p>;

  return (
    <>
      <header className="top">
        <div>
          <p className="nav-label">{portfolio.base_currency} · benchmark {report.benchmark}</p>
          <h2>{portfolio.name}</h2>
          <p className="sub">{report.start || "—"} to {report.end} · {report.observations} daily observations</p>
        </div>
        <div>
          <div className="value">{money(report.current_value)}</div>
          <p className={`sub ${tone(report.twr)}`}>TWR {pct(report.twr)} · cash {money(report.cash)}</p>
          <div className="presets">
            {[["all", "All"], ["1y", "1Y"], ["ytd", "YTD"]].map(([key, label]) => (
              <button key={key} type="button" className={preset === key ? "active" : ""} onClick={() => setPreset(key)}>{label}</button>
            ))}
          </div>
        </div>
      </header>
      {error ? <p className="banner">{error}</p> : null}
      <Metrics report={report} />
      <section className="grid-2">
        <ValueChart report={report} />
        <AllocationChart report={report} />
      </section>
      <DrawdownChart report={report} />
      <section className="grid-3">
        <Holdings report={report} />
        <TradeForm portfolio={portfolio} instruments={instruments} end={end} onChanged={onChanged} />
        <Transactions rows={transactions} />
      </section>
      <section className="grid-2">
        <FrontierChart frontier={frontier} />
        <Rebalance portfolio={portfolio} report={report} instruments={instruments} end={end} onChanged={onChanged} />
      </section>
    </>
  );
}

function Metrics({ report }) {
  const items = [
    ["Time-weighted", pct(report.twr)],
    ["Annualized", pct(report.annualized_return)],
    ["IRR", pct(report.irr)],
    ["Volatility", pct(report.volatility)],
    ["Sharpe", report.sharpe === null ? "—" : report.sharpe.toFixed(2)],
    ["Max drawdown", pct(report.max_drawdown)],
    ["VaR 95 hist.", pct(report.var_95_historical)],
    ["VaR 95 $", money(report.var_95_historical_dollar)],
    ["Beta", report.beta === null ? "—" : report.beta.toFixed(2)],
    ["Alpha", pct(report.alpha)],
    ["Parametric VaR", pct(report.var_95_parametric)],
    ["Risk-free", pct(report.risk_free_rate)],
  ];
  return (
    <section className="metrics">
      {items.map(([label, value]) => (
        <div className="metric" key={label}>
          <span>{label}</span>
          <strong>{value}</strong>
        </div>
      ))}
    </section>
  );
}

function ValueChart({ report }) {
  const canvas = useChart(() => ({
    type: "line",
    data: {
      labels: report.series.map((point) => point.date),
      datasets: [
        {
          label: "Portfolio",
          data: report.series.map((point) => point.value),
          borderColor: "#7c2430",
          backgroundColor: "transparent",
          pointRadius: 0,
          borderWidth: 2,
          tension: 0.15,
        },
        {
          label: report.benchmark,
          data: report.series.map((point) => point.benchmark_value),
          borderColor: "#1c5e66",
          borderDash: [4, 4],
          pointRadius: 0,
          borderWidth: 1.5,
          tension: 0.15,
        },
      ],
    },
    options: chartOptions("Value"),
  }), [report]);
  return (
    <section className="panel">
      <h3>Market value</h3>
      <canvas ref={canvas} height="120" />
      <p className="caption">Benchmark is scaled to the portfolio’s first positive value. It is a price series, not a total-return index.</p>
    </section>
  );
}

function DrawdownChart({ report }) {
  const canvas = useChart(() => ({
    type: "line",
    data: {
      labels: report.series.map((point) => point.date),
      datasets: [{
        label: "Drawdown",
        data: report.series.map((point) => point.drawdown),
        borderColor: "#7c2430",
        backgroundColor: "rgba(124, 36, 48, 0.12)",
        fill: true,
        pointRadius: 0,
        tension: 0.15,
      }],
    },
    options: chartOptions("Drawdown", (value) => pct(value)),
  }), [report]);
  return (
    <section className="panel">
      <h3>Drawdown</h3>
      <canvas ref={canvas} height="80" />
      <p className="caption">
        Peak {report.max_drawdown_peak || "—"} to trough {report.max_drawdown_trough || "—"}.
      </p>
    </section>
  );
}

function AllocationChart({ report }) {
  const slices = report.allocation || [];
  const canvas = useChart(() => ({
    type: "doughnut",
    data: {
      labels: slices.map((row) => row.symbol),
      datasets: [{
        data: slices.map((row) => row.market_value),
        backgroundColor: slices.map((_, index) => PALETTE[index % PALETTE.length]),
        borderWidth: 0,
      }],
    },
    options: { plugins: { legend: { position: "bottom" } } },
  }), [report]);
  return (
    <section className="panel">
      <h3>Allocation</h3>
      <canvas ref={canvas} />
    </section>
  );
}

function Holdings({ report }) {
  return (
    <section className="panel">
      <h3>Holdings</h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Symbol</th>
              <th className="num">Qty</th>
              <th className="num">Avg</th>
              <th className="num">Price</th>
              <th className="num">Value</th>
              <th className="num">P&L</th>
            </tr>
          </thead>
          <tbody>
            {(report.holdings || []).map((row) => (
              <tr key={row.symbol}>
                <td>{row.symbol}<div className="caption">{row.name}</div></td>
                <td className="num">{shares(row.quantity)}</td>
                <td className="num">{money(row.avg_cost)}</td>
                <td className="num">{money(row.price)}</td>
                <td className="num">{money(row.market_value)}</td>
                <td className={`num ${tone(row.unrealized_pnl)}`}>{money(row.unrealized_pnl)}</td>
              </tr>
            ))}
            <tr>
              <td>CASH</td>
              <td className="num" colSpan={4}>{money(report.cash)}</td>
              <td />
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Transactions({ rows }) {
  return (
    <section className="panel">
      <h3>Blotter</h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>Date</th><th>Type</th><th>Symbol</th><th className="num">Amount</th></tr>
          </thead>
          <tbody>
            {rows.slice(0, 12).map((row) => (
              <tr key={row.id}>
                <td>{row.executed_on}</td>
                <td>{row.type}</td>
                <td>{row.symbol || "—"}</td>
                <td className="num">{money(row.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function TradeForm({ portfolio, instruments, end, onChanged }) {
  const [type, setType] = useState("DEPOSIT");
  const [symbol, setSymbol] = useState("AAPL");
  const [quantity, setQuantity] = useState("");
  const [amount, setAmount] = useState("");
  const [price, setPrice] = useState("");
  const [executedOn, setExecutedOn] = useState(end);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const needsSymbol = ["BUY", "SELL", "DIVIDEND"].includes(type);
  const needsQty = ["BUY", "SELL"].includes(type);

  async function submit(event) {
    event.preventDefault();
    setError("");
    const payload = { type, executed_on: executedOn, note: note || null };
    if (needsSymbol) payload.symbol = symbol;
    if (needsQty) payload.quantity = Number(quantity);
    if (type === "DIVIDEND") payload.per_share = Number(amount);
    if (type === "DEPOSIT" || type === "WITHDRAWAL") payload.amount = Number(amount);
    if (price) payload.price = Number(price);
    try {
      await api.trade(portfolio.id, payload);
      setQuantity("");
      setAmount("");
      setNote("");
      onChanged();
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <section className="panel">
      <h3>Book a trade</h3>
      <form className="stack" onSubmit={submit}>
        {error ? <p className="banner">{error}</p> : null}
        <label>
          Type
          <select value={type} onChange={(event) => setType(event.target.value)}>
            {["DEPOSIT", "WITHDRAWAL", "BUY", "SELL", "DIVIDEND"].map((item) => <option key={item}>{item}</option>)}
          </select>
        </label>
        {needsSymbol ? (
          <label>
            Symbol
            <select value={symbol} onChange={(event) => setSymbol(event.target.value)}>
              {instruments.map((item) => <option key={item.symbol} value={item.symbol}>{item.symbol} · {item.name}</option>)}
            </select>
          </label>
        ) : null}
        {needsQty ? (
          <label>Quantity<input value={quantity} onChange={(event) => setQuantity(event.target.value)} required /></label>
        ) : (
          <label>{type === "DIVIDEND" ? "Per share" : "Amount"}<input value={amount} onChange={(event) => setAmount(event.target.value)} required /></label>
        )}
        {needsQty ? (
          <label>Price, blank for the synthetic close<input value={price} onChange={(event) => setPrice(event.target.value)} /></label>
        ) : null}
        <label>Trade date<input type="date" value={executedOn} onChange={(event) => setExecutedOn(event.target.value)} required /></label>
        <label>Note<input value={note} onChange={(event) => setNote(event.target.value)} /></label>
        <button className="primary" type="submit">Post</button>
      </form>
    </section>
  );
}

function FrontierChart({ frontier }) {
  const canvas = useChart(() => {
    if (!frontier) {
      return { type: "scatter", data: { datasets: [] } };
    }
    const datasets = [
      {
        label: "Frontier",
        data: frontier.curve.map((point) => ({ x: point.risk, y: point.expected_return })),
        showLine: true,
        borderColor: "#7c2430",
        backgroundColor: "#7c2430",
        pointRadius: 2,
      },
      {
        label: "Assets",
        data: frontier.assets.map((point) => ({ x: point.risk, y: point.expected_return })),
        backgroundColor: "#1c5e66",
        pointRadius: 5,
      },
    ];
    if (frontier.min_variance) {
      datasets.push({
        label: "Min variance",
        data: [{ x: frontier.min_variance.risk, y: frontier.min_variance.expected_return }],
        backgroundColor: "#9a5a2a",
        pointRadius: 6,
      });
    }
    if (frontier.max_sharpe) {
      datasets.push({
        label: "Max Sharpe",
        data: [{ x: frontier.max_sharpe.risk, y: frontier.max_sharpe.expected_return }],
        backgroundColor: "#1b6a46",
        pointRadius: 6,
      });
    }
    if (frontier.portfolio) {
      datasets.push({
        label: "This portfolio",
        data: [{ x: frontier.portfolio.risk, y: frontier.portfolio.expected_return }],
        backgroundColor: "#241f1b",
        pointRadius: 7,
      });
    }
    return {
      type: "scatter",
      data: { datasets },
      options: chartOptions("Return", (value) => pct(value), (value) => pct(value)),
    };
  }, [frontier]);
  return (
    <section className="panel">
      <h3>Efficient frontier</h3>
      <canvas ref={canvas} height="140" />
      <p className="caption">{frontier ? frontier.method : "Frontier unavailable."} Inputs are historical mean and covariance, annualized on a 365-day calendar.</p>
    </section>
  );
}

function Rebalance({ portfolio, report, instruments, end, onChanged }) {
  const initial = useMemo(() => {
    const held = (report.holdings || []).map((row) => row.symbol);
    const symbols = held.length ? held : instruments.slice(0, 3).map((item) => item.symbol);
    const weight = symbols.length ? 1 / symbols.length : 0;
    return Object.fromEntries(symbols.map((symbol) => [symbol, weight]));
  }, [report, instruments]);
  const [targets, setTargets] = useState(initial);
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => setTargets(initial), [initial]);
  const sum = Object.values(targets).reduce((total, value) => total + Number(value || 0), 0);

  async function run(execute) {
    setError("");
    try {
      const result = await api.rebalance(portfolio.id, { targets, as_of: end, execute });
      setPreview(result);
      if (execute) onChanged();
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <section className="panel">
      <h3>Rebalance</h3>
      <div className="weights">
        {Object.entries(targets).map(([symbol, weight]) => (
          <FragmentRow key={symbol} symbol={symbol} weight={weight} onChange={(value) => setTargets({ ...targets, [symbol]: value })} />
        ))}
      </div>
      <p className="caption">Weights sum to {pct(sum)}. Unallocated weight stays in cash. Omitted holdings are sold.</p>
      {error ? <p className="banner">{error}</p> : null}
      <div className="row">
        <button className="ghost" type="button" onClick={() => run(false)}>Preview</button>
        <button className="primary" type="button" onClick={() => run(true)}>Execute</button>
      </div>
      {preview ? (
        <div className="table-wrap">
          <table>
            <thead><tr><th>Side</th><th>Symbol</th><th className="num">Qty</th><th className="num">Notional</th></tr></thead>
            <tbody>
              {preview.trades.map((trade) => (
                <tr key={`${trade.side}-${trade.symbol}`}>
                  <td>{trade.side}</td>
                  <td>{trade.symbol}</td>
                  <td className="num">{shares(trade.quantity)}</td>
                  <td className="num">{money(trade.notional)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}

function FragmentRow({ symbol, weight, onChange }) {
  return (
    <>
      <span>{symbol}</span>
      <input
        type="number"
        min="0"
        max="1"
        step="0.01"
        value={Number(weight).toFixed(2)}
        onChange={(event) => onChange(Number(event.target.value))}
      />
    </>
  );
}

function chartOptions(yLabel, yTick = (value) => money(value), xTick = undefined) {
  return {
    responsive: true,
    plugins: { legend: { position: "bottom" } },
    scales: {
      x: xTick ? { ticks: { callback: (value) => xTick(value) } } : { ticks: { maxTicksLimit: 6 } },
      y: { title: { display: true, text: yLabel }, ticks: { callback: (value) => yTick(value) } },
    },
  };
}
