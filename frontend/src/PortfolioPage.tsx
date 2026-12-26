// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useState } from "react";

import { addHolding, getPortfolio, getPortfolioPerformance, removeHolding } from "./api";
import type { Conversation, Period, PortfolioPageData, PortfolioPerformance, Position } from "./api";
import { Assistant } from "./Assistant";
import { Chart, Split } from "./charts";
import { MISSING, ago, change, daysSince, longDate, percent } from "./format";
import { HoldingDetails } from "./HoldingDetails";
import { PageHeader } from "./PageHeader";
import { useHidden, useMoney } from "./privacy";
import { useSettings } from "./settingsContext";
import { Choice, Dialog, IconButton } from "./ui";

const PERIODS: readonly (readonly [Period, string, number])[] = [
  ["1m", "1M", 31],
  ["3m", "3M", 92],
  ["6m", "6M", 183],
  ["1y", "1Y", 366],
  ["5y", "5Y", 1827],
];
const PRICES_EVERY = 5 * 60_000;
const SUGGESTIONS = [
  "How concentrated is my portfolio?",
  "Which holdings gained and lost the most?",
  "How much of my money is in single stocks?",
  "What would 7% a year for 20 years turn this into?",
];

const tone = (value: number | null) => (!value ? "" : value > 0 ? "up" : "down");

// What was shown last, so that coming back to the page shows it at once.
let keptPage: PortfolioPageData | null = null;
const keptPerformance = new Map<Period, PortfolioPerformance | null>();

/** "A", "A and B", "A, B and C". */
function listed(names: string[]): string {
  const last = names.at(-1) ?? "";
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${last}` : last;
}

function Performance({ stamp }: { stamp: string }) {
  const [period, setPeriod] = useState<Period>("all");
  const [found, setFound] = useState<{ period: Period; performance: PortfolioPerformance | null } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let current = true;
    getPortfolioPerformance(period)
      .then((performance) => {
        keptPerformance.set(period, performance);
        if (!current) return;
        setProblem(null);
        setFound({ period, performance });
      })
      .catch((error: Error) => current && setProblem(error.message));
    return () => {
      current = false;
    };
  }, [period, stamp]);
  const kept = keptPerformance.get(period);
  const shown = found?.period === period || kept === undefined ? found : { period, performance: kept };
  const performance = shown?.performance;
  // Only the periods that leave something out of what is on record.
  const tracked = performance ? daysSince(performance.since) : 0;
  const shorter = PERIODS.filter(([, , days]) => days < tracked).map(([id, name]) => [id, name] as const);
  return (
    <section>
      <div className="section-head">
        <h2>Your performance</h2>
        {shorter.length > 0 && (
          <Choice label="Period" value={period} options={[...shorter, ["all", "All"] as const]} onChange={setPeriod} />
        )}
      </div>
      {problem && <p className="problem">{problem}</p>}
      {!shown && !problem && <p className="dim">Getting prices…</p>}
      {shown && !performance && <p className="dim">There are no prices to work it out from.</p>}
      {performance && performance.portfolio.length < 2 && (
        <p className="dim">
          Marmalade started keeping track on {longDate(performance.since)} and can't see what you held before. The
          chart appears after the next day the market trades.
        </p>
      )}
      {performance && performance.portfolio.length > 1 && (
        <div className={shown.period !== period ? "stale" : ""}>
          <Chart
            kind="line"
            title="Your return and the S&P 500 in percent"
            labels={performance.portfolio.map((p) => p.date)}
            series={[
              { name: "You", values: performance.portfolio.map((p) => p.value) },
              { name: "S&P 500", values: performance.benchmark.map((p) => p.value) },
            ]}
            unit="percent"
          />
          <dl className="stats">
            <div>
              <dt>You</dt>
              <dd className={tone(performance.change)}>{percent(performance.change, 1, true)}</dd>
            </div>
            <div>
              <dt>S&amp;P 500</dt>
              <dd className={tone(performance.benchmark_change)}>{percent(performance.benchmark_change, 1, true)}</dd>
            </div>
            {performance.volatility !== null && (
              <div data-tip="How much the value swings in a year. The S&P 500 is usually around 15%.">
                <dt>Volatility</dt>
                <dd>{percent(performance.volatility)}</dd>
              </div>
            )}
            {performance.beta !== null && (
              <div data-tip="How strongly it moves with the S&P 500. 1 is the same, above 1 is more.">
                <dt>Beta</dt>
                <dd>{performance.beta.toFixed(2)}</dd>
              </div>
            )}
            <div data-tip="The largest fall from a high point in this period.">
              <dt>Worst drop</dt>
              <dd className={tone(performance.worst_drop)}>{percent(performance.worst_drop)}</dd>
            </div>
          </dl>
          <p className="dim">
            What you really held each day since {longDate(performance.since)}, dividends included. Money you add or
            take out doesn't count as a gain or a loss. There is no record from before that day.
            {performance.covered < 0.995 && ` Covers ${percent(performance.covered, 0)} of your holdings.`}
            {performance.volatility === null &&
              ` Volatility and beta appear after three weeks of trading days; there ${
                performance.days === 1 ? "is 1" : `are ${performance.days}`
              } so far.`}
          </p>
        </div>
      )}
    </section>
  );
}

type SortKey = "name" | "shares" | "price" | "value" | "gain" | "day_rate";

function Holdings({
  positions,
  live,
  onOpen,
}: {
  positions: Position[];
  live: boolean;
  onOpen: (position: Position) => void;
}) {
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
          {head("shares", "Shares", "number shares")}
          {head("price", "Price", "number price")}
          {head("value", "Value")}
          {live && head("day_rate", "Today", "number today")}
          {head("gain", "Gain")}
        </tr>
      </thead>
      <tbody>
        {rows.map((p) => (
          <tr key={`${p.symbol}${p.name}`} className={p.kind === "cash" ? "" : "opens"} onClick={() => p.kind !== "cash" && onOpen(p)}>
            <td>
              {p.kind === "cash" ? (
                <b>{p.name}</b>
              ) : (
                <button type="button" aria-label={`About ${p.symbol || p.name}`}>
                  <b>{p.symbol || p.name}</b>
                </button>
              )}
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
  const [data, setData] = useState(keptPage);
  const [problem, setProblem] = useState<string | null>(null);
  const [typing, setTyping] = useState(false);
  const [opened, setOpened] = useState<Position | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const { all, change: changeSettings } = useSettings();
  const market = all?.settings.market_data;
  const hidden = useHidden();

  const load = useCallback(
    (refresh = false) =>
      getPortfolio(refresh)
        .then((found) => {
          keptPage = found;
          setData(found);
          setProblem(null);
        })
        .catch((error: Error) => setProblem(error.message)),
    [],
  );
  useEffect(() => void load(), [load, market]);
  // Prices move while the page is open. Nothing is fetched while the market is shut.
  useEffect(() => {
    const timer = setInterval(() => void (document.hidden || load()), PRICES_EVERY);
    return () => clearInterval(timer);
  }, [load]);

  const p = data?.portfolio;
  const money = useMoney(p?.currency);
  const signed = (value: number) => (hidden ? "••••" : change(value, p?.currency));
  const live = p?.prices === "live";
  const unpaid = p?.positions.filter((x) => x.kind !== "cash" && x.gain === null).map((x) => x.symbol || x.name) ?? [];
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
            <button
              type="button"
              className="button sync"
              disabled={refreshing}
              onClick={update}
              data-tip={`Prices from ${p.as_of ? ago(p.as_of) : "earlier"}. Click to fetch them now.`}
            >
              {refreshing ? "Updating…" : p.market_open === false ? "Market closed" : `Prices ${p.as_of ? ago(p.as_of) : ""}`}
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
                  <div>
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
              {p.gain !== null && unpaid.length > 0 && (
                <p className="dim">
                  The gain leaves out {listed(unpaid)}, because there is no record of what you paid for{" "}
                  {unpaid.length === 1 ? "it" : "them"}.
                </p>
              )}
            </section>
            {market ? (
              <Performance stamp={`${p.as_of} ${p.value}`} />
            ) : (
              <p className="banner">
                These are the prices from {p.as_of ? longDate(p.as_of) : "your last sync"}. Live prices and performance
                come from Yahoo Finance, which is sent only the ticker symbols. Time Regulator says when the market has
                been open.{" "}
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
              <Holdings positions={p.positions} live={live} onOpen={setOpened} />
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
        {opened && p && (
          <HoldingDetails
            position={opened}
            currency={p.currency}
            market={market ?? false}
            onMarket={() => void changeSettings({ market_data: true })}
            onClose={() => setOpened(null)}
          />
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
