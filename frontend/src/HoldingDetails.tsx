// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from "react";

import { getDetails, getPrices } from "./api";
import type { Details, Period, Point, Position } from "./api";
import { Chart } from "./charts";
import { ago, change, fact, percent } from "./format";
import { useHidden, useMoney } from "./privacy";
import { Choice, Dialog, IconButton } from "./ui";

type Span = Exclude<Period, "all">;
const SPANS: readonly (readonly [Span, string])[] = [
  ["1m", "1M"],
  ["3m", "3M"],
  ["6m", "6M"],
  ["1y", "1Y"],
  ["5y", "5Y"],
];
const KINDS: Record<string, string> = { stock: "Stock", etf: "ETF", fund: "Fund", crypto: "Crypto", bond: "Bond" };
const tone = (value: number | null) => (!value ? "" : value > 0 ? "up" : "down");

function Prices({ position, currency }: { position: Position; currency: string }) {
  const [span, setSpan] = useState<Span>("1y");
  const [found, setFound] = useState<{ span: Span; points: Point[] } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const { symbol, kind } = position;
  useEffect(() => {
    let current = true;
    getPrices(symbol, kind, span)
      .then((points) => {
        if (!current) return;
        setFound({ span, points });
        setProblem(null);
      })
      .catch((error: Error) => current && setProblem(error.message));
    return () => {
      current = false;
    };
  }, [symbol, kind, span]);
  const points = found?.points ?? [];
  const moved = points.length > 1 ? points[points.length - 1].value / points[0].value - 1 : null;
  return (
    <section>
      <div className="section-head">
        <h3>
          Price{" "}
          {moved !== null && found?.span === span && <span className={tone(moved)}>{percent(moved, 1, true)}</span>}
        </h3>
        <Choice label="Period" value={span} options={SPANS} onChange={setSpan} />
      </div>
      <div className={`price-chart ${found && found.span !== span ? "stale" : ""}`}>
        {problem ? (
          <p className="problem">{problem}</p>
        ) : !found ? (
          <p className="dim">Getting prices…</p>
        ) : points.length < 2 ? (
          <p className="dim">There are no past prices for it.</p>
        ) : (
          <Chart
            kind="line"
            title={`Price of ${symbol}`}
            labels={points.map((p) => p.date)}
            series={[{ name: symbol, values: points.map((p) => p.value) }]}
            unit="money"
            currency={currency}
            height={200}
            always
          />
        )}
      </div>
    </section>
  );
}

/** What opens when a holding is clicked: the user's share of it, its price and its main figures. */
export function HoldingDetails({
  position: p,
  currency,
  market,
  onMarket,
  onClose,
}: {
  position: Position;
  currency: string;
  market: boolean;
  onMarket: () => void;
  onClose: () => void;
}) {
  const [details, setDetails] = useState<Details | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [whole, setWhole] = useState(false);
  const money = useMoney(currency);
  const hidden = useHidden();
  const known = market && Boolean(p.symbol);
  useEffect(() => {
    if (!known) return;
    let current = true;
    getDetails(p.symbol, p.kind)
      .then((found) => current && setDetails(found))
      .catch((error: Error) => current && setProblem(error.message));
    return () => {
      current = false;
    };
  }, [known, p.symbol, p.kind]);

  const what = [KINDS[p.kind], details?.industry || details?.sector || p.sector].filter(Boolean).join(", ");
  const own: [string, string, string][] = [
    ["Value", money(p.value), ""],
    ["Share of portfolio", percent(p.weight), ""],
    ...(p.shares
      ? ([["Shares", hidden ? "••••" : p.shares.toLocaleString("en-US", { maximumFractionDigits: 4 }), ""]] as [string, string, string][])
      : []),
    ...(p.cost !== null ? ([["You paid", money(p.cost), ""]] as [string, string, string][]) : []),
    ...(p.gain !== null
      ? ([["Gain", `${hidden ? "••••" : change(p.gain, currency)} (${percent(p.gain_rate ?? 0, 1, true)})`, tone(p.gain)]] as [string, string, string][])
      : []),
    ["Held in", p.accounts.join(", "), ""],
  ];
  return (
    <Dialog title={p.name} className="holding" onClose={onClose}>
      <header>
        <div>
          <h2>{p.symbol || p.name}</h2>
          <p>{[p.symbol && (details?.name ?? p.name), what].filter(Boolean).join(" · ")}</p>
        </div>
        {p.price !== null && (
          <div className="holding-price">
            <strong>{fact(p.price, "price", currency)}</strong>
            {p.day_rate !== null && <span className={tone(p.day_rate)}>{percent(p.day_rate, 2, true)} today</span>}
          </div>
        )}
        <IconButton icon="close" label="Close" onClick={onClose} />
      </header>
      {known && <Prices position={p} currency={currency} />}
      <section>
        <h3>What you hold</h3>
        <dl className="facts">
          {own.map(([name, value, style]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd className={style}>{value}</dd>
            </div>
          ))}
        </dl>
      </section>
      {known && (
        <section>
          <h3>Key figures</h3>
          {problem ? (
            <p className="dim">{problem}</p>
          ) : !details ? (
            <p className="dim">Looking it up…</p>
          ) : (
            <>
              <dl className="facts">
                {details.facts.map((f) => (
                  <div key={f.name}>
                    <dt>{f.name}</dt>
                    <dd>{fact(f.value, f.unit, details.currency)}</dd>
                  </div>
                ))}
              </dl>
              {details.about && (
                <p className="about">
                  {whole || details.about.length < 320 ? details.about : `${details.about.slice(0, 280).replace(/\s\S*$/, "")}… `}
                  {!whole && details.about.length >= 320 && (
                    <button type="button" className="text-button" onClick={() => setWhole(true)}>
                      More
                    </button>
                  )}
                </p>
              )}
              <p className="dim">
                From {details.source}, {ago(details.fetched_at)}. Past prices count dividends as reinvested.
              </p>
            </>
          )}
        </section>
      )}
      {!market && (
        <p className="banner">
          Live market data adds its price history, key figures and what it does.{" "}
          <button type="button" className="text-button" onClick={onMarket}>
            Turn on
          </button>
        </p>
      )}
    </Dialog>
  );
}
