// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useState } from "react";

import { addHolding, getPortfolio, getPortfolioHistory, removeHolding } from "./api";
import type { Conversation, Period, PortfolioHistory, PortfolioPageData, Position } from "./api";
import { Assistant } from "./Assistant";
import { Chart, Split } from "./charts";
import { MISSING, ago, change, longDate, percent } from "./format";
import { PageHeader } from "./PageHeader";
import { useHidden, useMoney } from "./privacy";
import { useSettings } from "./settingsContext";
import { Choice, Dialog, IconButton } from "./ui";

const PERIODS: readonly (readonly [Period, string])[] = [
  ["1m", "1M"],
  ["3m", "3M"],
  ["6m", "6M"],
  ["1y", "1Y"],
  ["5y", "5Y"],
];
const SUGGESTIONS = [
  "How concentrated is my portfolio?",
  "Which holdings gained and lost the most?",
  "How much of my money is in single stocks?",
  "What would 7% a year for 20 years turn this into?",
];

const tone = (value: number | null) => (!value ? "" : value > 0 ? "up" : "down");

function Performance() {
  const [period, setPeriod] = useState<Period>("1y");
  const [found, setFound] = useState<{ period: Period; history: PortfolioHistory | null } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let current = true;
    getPortfolioHistory(period)
      .then((history) => {
        if (!current) return;
        setProblem(null);
        setFound({ period, history });
      })
      .catch((error: Error) => current && setProblem(error.message));
    return () => {
      current = false;
    };
  }, [period]);
  const history = found?.history;
  return (
    <section>
      <div className="section-head">
        <h2>Today's holdings against the market</h2>
        <Choice label="Period" value={period} options={PERIODS} onChange={setPeriod} />
      </div>
      {problem && <p className="problem">{problem}</p>}
      {!found && !problem && <p className="dim">Getting prices…</p>}
      {found && !history && <p className="dim">There isn't enough price history for this period.</p>}
      {history && (
        <div className={found.period !== period ? "stale" : ""}>
          <Chart
            kind="line"
            title="Growth of your holdings and the S&P 500 in percent"
            labels={history.portfolio.map((p) => p.date)}
            series={[
              { name: "Your holdings", values: history.portfolio.map((p) => p.value) },
              { name: "S&P 500", values: history.benchmark.map((p) => p.value) },
            ]}
            unit="percent"
          />
          <dl className="stats">
            <div>
              <dt>Your holdings</dt>
              <dd>{percent(history.change, 1, true)}</dd>
            </div>
            <div>
              <dt>S&amp;P 500</dt>
              <dd>{percent(history.benchmark_change, 1, true)}</dd>
            </div>
            <div data-tip="How much the value swings in a year. The S&P 500 is usually around 15%.">
              <dt>Volatility</dt>
              <dd>{percent(history.volatility)}</dd>
            </div>
            <div data-tip="How strongly it moves with the S&P 500. 1 is the same, above 1 is more.">
              <dt>Beta</dt>
              <dd>{history.beta === null ? MISSING : history.beta.toFixed(2)}</dd>
            </div>
            <div data-tip="The largest fall from a high point in this period.">
              <dt>Worst drop</dt>
              <dd>{percent(history.worst_drop)}</dd>
            </div>
          </dl>
          <p className="dim">
            This is how what you hold today would have done, dividends included. It isn't your own return, because
            earlier buying and selling isn't in it.
            {history.covered < 0.995 && ` Covers ${percent(history.covered, 0)} of your holdings.`}
          </p>
        </div>
      )}
    </section>
  );
}

type SortKey = "name" | "value" | "gain" | "gain_rate" | "day_rate";

function Holdings({ positions, live }: { positions: Position[]; live: boolean }) {
  const [sort, setSort] = useState<{ key: SortKey; down: boolean }>({ key: "value", down: true });
  const money = useMoney();
  const hidden = useHidden();
  const rows = [...positions].sort((a, b) => {
    const [x, y] = sort.key === "name" ? [a.symbol || a.name, b.symbol || b.name] : [a[sort.key], b[sort.key]];
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;
    const order = typeof x === "string" ? x.localeCompare(String(y)) : x - Number(y);
    return sort.down ? -order : order;
  });
  const head = (key: SortKey, name: string, className = "number") => (
    <th className={className} aria-sort={sort.key === key ? (sort.down ? "descending" : "ascending") : undefined}>
      <button type="button" onClick={() => setSort({ key, down: sort.key === key ? !sort.down : key !== "name" })}>
        {name}
        {sort.key === key && <span aria-hidden="true">{sort.down ? " ↓" : " ↑"}</span>}
      </button>
    </th>
  );
  return (
    <table className="wide holdings">
      <thead>
        <tr>
          {head("name", "Holding", "")}
          <th className="number shares">Shares</th>
          <th className="number price">Price</th>
          {head("value", "Value")}
          {live && head("day_rate", "Today", "number today")}
          {head("gain", "Gain")}
        </tr>
      </thead>
      <tbody>
        {rows.map((p) => (
          <tr key={`${p.symbol}${p.name}`}>
            <td>
              <b>{p.symbol || p.name}</b>
              {p.symbol && <small>{p.name}</small>}
            </td>
            <td className="number shares">
              {p.kind === "cash" || !p.shares
                ? ""
                : hidden
                  ? "••••"
                  : p.shares.toLocaleString("en-US", { maximumFractionDigits: 3 })}
            </td>
            <td className="number price">{p.price === null ? "" : change(p.price).replace("+", "")}</td>
            <td className="number">
              {money(p.value)}
              <small>{percent(p.weight)}</small>
            </td>
            {live && <td className={`number today ${tone(p.day_rate)}`}>{p.day_rate === null ? "" : percent(p.day_rate, 2, true)}</td>}
            <td className={`number ${tone(p.gain)}`}>
              {p.gain === null ? (
                <span className="dim">{p.kind === "cash" ? "" : MISSING}</span>
              ) : (
                <>
                  {hidden ? "••••" : change(p.gain)}
                  <small>{percent(p.gain_rate ?? 0, 1, true)}</small>
                </>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function TypedHoldings({ data, onClose, onChanged }: { data: PortfolioPageData; onClose: () => void; onChanged: () => void }) {
  const [symbol, setSymbol] = useState("");
  const [shares, setShares] = useState("");
  const [cost, setCost] = useState("");
  const [price, setPrice] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const money = useMoney();
  const number = (text: string) => (text.trim() ? Number(text.replace(/[$,\s]/g, "")) : undefined);

  async function add() {
    setBusy(true);
    try {
      await addHolding({ symbol, shares: number(shares) ?? 0, cost_per_share: number(cost), price: number(price) });
      setSymbol("");
      setShares("");
      setCost("");
      setPrice("");
      setProblem(null);
      onChanged();
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog title="Holdings you type in" className="typed" onClose={onClose}>
      <h2>Holdings you type in</h2>
      <p>For a brokerage that doesn't share what you hold.</p>
      {data.typed.length > 0 && (
        <ul>
          {data.typed.map((h) => (
            <li key={h.id}>
              <span>
                <b>{h.symbol}</b> {h.shares.toLocaleString("en-US")} shares
                {h.cost_per_share !== null && ` at ${money(h.cost_per_share)}`}
              </span>
              <IconButton icon="trash" label={`Remove ${h.symbol}`} size={16} onClick={() => void removeHolding(h.id).then(onChanged)} />
            </li>
          ))}
        </ul>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void add();
        }}
      >
        <label>
          Symbol
          <input type="text" value={symbol} placeholder="VTI" onChange={(event) => setSymbol(event.target.value)} />
        </label>
        <label>
          Shares
          <input type="text" inputMode="decimal" value={shares} onChange={(event) => setShares(event.target.value)} />
        </label>
        <label>
          Paid per share
          <input type="text" inputMode="decimal" value={cost} onChange={(event) => setCost(event.target.value)} />
        </label>
        <label>
          {data.market_data ? "Price (looked up)" : "Price now"}
          <input type="text" inputMode="decimal" value={price} onChange={(event) => setPrice(event.target.value)} />
        </label>
        {problem && <p className="problem">{problem}</p>}
        <footer>
          <button type="button" className="button" onClick={onClose}>
            Done
          </button>
          <button type="submit" className="button primary" disabled={busy || !symbol.trim() || !(Number(number(shares)) > 0)}>
            Add
          </button>
        </footer>
      </form>
    </Dialog>
  );
}

export function PortfolioPage({
  conversations,
  assistant,
  onAssistant,
  onMoney,
  onChanged,
  onChatCreated,
  onExpand,
}: {
  conversations: Conversation[];
  assistant: boolean;
  onAssistant: (open: boolean) => void;
  onMoney: () => void;
  onChanged: () => void;
  onChatCreated: () => void;
  onExpand: (id: string) => void;
}) {
  const [data, setData] = useState<PortfolioPageData | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [typing, setTyping] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const { all, change: changeSettings } = useSettings();
  const market = all?.settings.market_data;
  const hidden = useHidden();

  const load = useCallback(
    (refresh = false) =>
      getPortfolio(refresh)
        .then((found) => {
          setData(found);
          setProblem(null);
        })
        .catch((error: Error) => setProblem(error.message)),
    [],
  );
  useEffect(() => void load(), [load, market]);

  const p = data?.portfolio;
  const money = useMoney(p?.currency);
  const signed = (value: number) => (hidden ? "••••" : change(value, p?.currency));
  const live = p?.prices === "live";
  const update = () => {
    setRefreshing(true);
    void load(true).finally(() => setRefreshing(false));
  };
  const changed = () => {
    void load();
    onChanged();
  };

  return (
    <div className="page">
      <main>
        <PageHeader title="Portfolio" assistant={assistant} onAssistant={() => onAssistant(!assistant)}>
          {live && (
            <button type="button" className="button sync" disabled={refreshing} onClick={update}>
              {refreshing ? "Updating…" : `Prices ${p.as_of ? ago(p.as_of) : ""}`}
            </button>
          )}
        </PageHeader>
        {problem && <p className="problem">{problem}</p>}
        {!data && !problem && <p className="dim">Loading…</p>}
        {p && !p.positions.length && (
          <div className="connect">
            <h2>No investments yet</h2>
            <p>Connect a brokerage on the Money page, or type in what you hold.</p>
            <p className="buttons">
              <button type="button" className="button primary" onClick={onMoney}>
                Go to Money
              </button>
              <button type="button" className="button" onClick={() => setTyping(true)}>
                Type in holdings
              </button>
            </p>
          </div>
        )}
        {p && p.positions.length > 0 && (
          <>
            {data.connection?.kind === "sample" && (
              <p className="banner">This is sample data, with made-up holdings.</p>
            )}
            <section className="hero">
              <p>Portfolio value</p>
              <strong>{money(p.value)}</strong>
              <dl>
                {p.day_change !== null && (
                  <div>
                    <dt>Today</dt>
                    <dd className={tone(p.day_change)}>
                      {signed(p.day_change)} <small>{percent(p.day_rate ?? 0, 2, true)}</small>
                    </dd>
                  </div>
                )}
                {p.gain !== null && (
                  <div data-tip={p.cost_coverage < 0.995 ? `What you paid is known for ${percent(p.cost_coverage, 0)} of it` : undefined}>
                    <dt>Gain since you bought</dt>
                    <dd className={tone(p.gain)}>
                      {signed(p.gain)} <small>{percent(p.gain_rate ?? 0, 1, true)}</small>
                    </dd>
                  </div>
                )}
                <div>
                  <dt>Largest holding</dt>
                  <dd>{percent(p.top_weight)}</dd>
                </div>
                <div>
                  <dt>Top five</dt>
                  <dd>{percent(p.top_five_weight)}</dd>
                </div>
              </dl>
              {p.gain !== null && p.cost_coverage < 0.995 && (
                <p className="dim">What you paid is known for {percent(p.cost_coverage, 0)} of it, so the gain covers that part.</p>
              )}
            </section>
            {market ? (
              <Performance key={p.positions.map((held) => `${held.symbol} ${held.shares}`).join()} />
            ) : (
              <p className="banner">
                These are the prices from {p.as_of ? longDate(p.as_of) : "your last sync"}. Live prices and performance
                come from Yahoo Finance, which is sent only the ticker symbols.{" "}
                <button type="button" className="text-button" onClick={() => void changeSettings({ market_data: true })}>
                  Turn on
                </button>
              </p>
            )}
            <section>
              <div className="section-head">
                <h2>Holdings</h2>
                <button type="button" className="text-button" onClick={() => setTyping(true)}>
                  Type in holdings
                </button>
              </div>
              <Holdings positions={p.positions} live={live} />
            </section>
            <section>
              <h2>How it's divided</h2>
              <div className="splits">
                <div>
                  <h3>By type</h3>
                  <Split title="By type" slices={p.by_kind} currency={p.currency} />
                </div>
                {p.by_account.length > 1 && (
                  <div>
                    <h3>By account</h3>
                    <Split title="By account" slices={p.by_account} currency={p.currency} />
                  </div>
                )}
                {p.by_sector.length > 1 && (
                  <div>
                    <h3>Single stocks by sector</h3>
                    <Split title="Single stocks by sector" slices={p.by_sector} currency={p.currency} />
                  </div>
                )}
              </div>
            </section>
          </>
        )}
        {typing && data && <TypedHoldings data={data} onClose={() => setTyping(false)} onChanged={changed} />}
      </main>
      {assistant && (
        <Assistant
          place="portfolio"
          conversations={conversations}
          greeting="Ask about your investments"
          suggestions={SUGGESTIONS}
          onCreated={onChatCreated}
          onExpand={onExpand}
          onClose={() => onAssistant(false)}
        />
      )}
    </div>
  );
}
