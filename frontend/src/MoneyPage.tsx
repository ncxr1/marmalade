// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";
import type { ReactNode } from "react";

import { syncBank } from "./api";
import type { Conversation, MoneyOverview, TransactionFilter } from "./api";
import { Accounts } from "./Accounts";
import { Assistant } from "./Assistant";
import { Budgets } from "./Budgets";
import { Chart } from "./charts";
import { ConnectBank } from "./ConnectBank";
import { ago, longDate, monthName, percent } from "./format";
import { Icon } from "./icons";
import { PageHeader } from "./PageHeader";
import { useMoney } from "./privacy";
import { Transactions } from "./Transactions";

type Tab = "overview" | "transactions" | "budgets" | "bills" | "accounts";
const TABS: readonly (readonly [Tab, string])[] = [
  ["overview", "Overview"],
  ["transactions", "Transactions"],
  ["budgets", "Budgets"],
  ["bills", "Bills"],
  ["accounts", "Accounts"],
];
const EVERYTHING: TransactionFilter = { search: "", category: "", month: "" };
const SUGGESTIONS = [
  "How is this month going compared to last month?",
  "Where could I cut back?",
  "Chart my dining and groceries by month",
  "Which subscriptions do I pay for?",
];

function Figure({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Overview({
  data,
  onFilter,
  onTab,
}: {
  data: MoneyOverview;
  onFilter: (filter: TransactionFilter) => void;
  onTab: (tab: Tab) => void;
}) {
  const { totals, months, pace, cash } = data;
  const [month, setMonth] = useState(months.at(-1)?.month ?? "");
  const money = useMoney(totals.currency);
  const shown = months.find((m) => m.month === month) ?? months.at(-1);
  const difference = pace.this_month - pace.last_month_same_day;
  const most = Math.max(...(shown?.categories.map((c) => c.amount) ?? [0]), 1);
  const year = months.slice(-12);
  return (
    <>
      <section className="hero">
        <p>Net worth</p>
        <strong>{money(totals.net_worth)}</strong>
        <dl>
          <Figure name="Cash">{money(totals.cash)}</Figure>
          <Figure name="Investments">{money(totals.invested)}</Figure>
          <Figure name="You owe">{money(totals.owed)}</Figure>
          {pace.comparable && (
            <Figure name="Spent this month">
              {money(pace.this_month)}{" "}
              <small>
                {Math.abs(difference) < 1
                  ? "same as last month by now"
                  : `${money(Math.abs(difference), 0)} ${difference > 0 ? "more" : "less"} than last month by now`}
              </small>
            </Figure>
          )}
        </dl>
        {totals.other_currencies.length > 0 && (
          <p className="dim">Accounts in {totals.other_currencies.join(", ")} are not in these totals.</p>
        )}
      </section>

      {data.notices.length > 0 && (
        <ul className="notices">
          {data.notices.map((notice) => (
            <li key={notice.text}>
              <Icon name="warning" size={16} />
              <span>{notice.text}</span>
              <button
                type="button"
                className="text-button"
                onClick={() => {
                  if (notice.merchant) onFilter({ ...EVERYTHING, search: notice.merchant });
                  else onTab("budgets");
                }}
              >
                Look
              </button>
            </li>
          ))}
        </ul>
      )}

      {year.length > 1 && (
        <section>
          <h2>Income and spending</h2>
          <Chart
            kind="bar"
            title="Income and spending by month"
            labels={year.map((m) => m.month)}
            series={[
              { name: "Income", values: year.map((m) => m.income) },
              { name: "Spending", values: year.map((m) => m.spending) },
            ]}
            unit="money"
            currency={totals.currency}
            partial={year.at(-1)?.partial}
          />
        </section>
      )}

      {shown && (
        <section>
          <div className="section-head">
            <h2>Where it went</h2>
            <select aria-label="Month" value={shown.month} onChange={(event) => setMonth(event.target.value)}>
              {[...months].reverse().map((m) => (
                <option key={m.month} value={m.month}>
                  {monthName(m.month, "long")}
                </option>
              ))}
            </select>
          </div>
          <ul className="bars">
            {shown.categories.map(({ category, amount }) => (
              <li key={category}>
                <button type="button" onClick={() => onFilter({ ...EVERYTHING, category, month: shown.month })}>
                  <span>{category}</span>
                  <i>
                    <b style={{ width: `${Math.max(0, (amount / most) * 100)}%` }} />
                  </i>
                  <em>{money(amount)}</em>
                  <small>{shown.spending > 0 && amount > 0 ? percent(amount / shown.spending, 0) : ""}</small>
                </button>
              </li>
            ))}
          </ul>
          {!shown.categories.length && <p className="dim">Nothing spent yet this month.</p>}
        </section>
      )}

      {cash.length > 7 && (
        <section>
          <h2>Cash over time</h2>
          <Chart
            kind="line"
            title="Cash in checking and savings by day"
            labels={cash.map((p) => p.date)}
            series={[{ name: "Cash", values: cash.map((p) => p.value) }]}
            unit="money"
            currency={totals.currency}
          />
          <p className="dim">Worked back from today's balances through your transactions.</p>
        </section>
      )}

      {data.net_worth.length > 7 && (
        <section>
          <h2>Net worth over time</h2>
          <Chart
            kind="line"
            title="Net worth by day"
            labels={data.net_worth.map((p) => p.date)}
            series={[{ name: "Net worth", values: data.net_worth.map((p) => p.value) }]}
            unit="money"
            currency={totals.currency}
          />
        </section>
      )}
    </>
  );
}

function Bills({ data, onFilter }: { data: MoneyOverview; onFilter: (filter: TransactionFilter) => void }) {
  const money = useMoney(data.totals.currency);
  const monthly = data.recurring.reduce((sum, r) => sum + r.monthly, 0);
  if (!data.recurring.length) {
    return <p className="dim">Nothing repeats often enough yet. Bills show up here after three payments.</p>;
  }
  return (
    <>
      <p className="dim">
        {data.recurring.length} bills and subscriptions, about {money(monthly)} a month.
      </p>
      <table className="wide">
        <thead>
          <tr>
            <th>Merchant</th>
            <th className="minor">Category</th>
            <th className="minor">How often</th>
            <th>Next expected</th>
            <th className="number">Amount</th>
          </tr>
        </thead>
        <tbody>
          {data.recurring.map((r) => (
            <tr key={r.merchant}>
              <td>
                <button type="button" className="text-button plain" onClick={() => onFilter({ ...EVERYTHING, search: r.merchant })}>
                  {r.merchant}
                </button>
                {r.was !== null && <em className="tag">Was {money(r.was)}</em>}
              </td>
              <td className="minor">{r.category}</td>
              <td className="minor capital">{r.cadence}</td>
              <td className="nowrap">{longDate(r.next)}</td>
              <td className="number">{money(r.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

export function MoneyPage({
  data,
  problem,
  conversations,
  assistant,
  onAssistant,
  onChanged,
  onChatCreated,
  onExpand,
}: {
  data: MoneyOverview | null;
  problem: string | null;
  conversations: Conversation[];
  assistant: boolean;
  onAssistant: (open: boolean) => void;
  onChanged: () => void;
  onChatCreated: () => void;
  onExpand: (id: string) => void;
}) {
  const [tab, setTab] = useState<Tab>("overview");
  const [filter, setFilter] = useState(EVERYTHING);
  const [syncing, setSyncing] = useState(false);
  const [syncProblem, setSyncProblem] = useState<string | null>(null);
  const [connecting, setConnecting] = useState(false);
  const link = data?.connection;

  const show = (next: TransactionFilter) => {
    setFilter(next);
    setTab("transactions");
  };
  const sync = () => {
    setSyncing(true);
    setSyncProblem(null);
    void syncBank()
      .catch((error: Error) => setSyncProblem(error.message))
      .finally(() => {
        setSyncing(false);
        onChanged();
      });
  };
  const trouble = syncProblem ?? link?.last_error;

  return (
    <div className="page">
      <main>
        <PageHeader title="Money" assistant={assistant} onAssistant={() => onAssistant(!assistant)}>
          {link?.kind === "simplefin" && (
            <button type="button" className="button sync" disabled={syncing} onClick={sync}>
              {syncing ? "Syncing…" : link.last_sync ? `Synced ${ago(link.last_sync)}` : "Sync now"}
            </button>
          )}
        </PageHeader>
        {problem && <p className="problem">{problem}</p>}
        {!data && !problem && <p className="dim">Loading…</p>}
        {data && !data.accounts.length && !link && <ConnectBank sample={false} onDone={onChanged} />}
        {data && (data.accounts.length > 0 || link) && (
          <>
            {link?.kind === "sample" && (
              <p className="banner">
                This is sample data.{" "}
                <button type="button" className="text-button" onClick={() => setConnecting(!connecting)}>
                  {connecting ? "Not now" : "Connect your bank"}
                </button>
              </p>
            )}
            {connecting && link?.kind === "sample" && (
              <ConnectBank
                sample
                onDone={() => {
                  setConnecting(false);
                  onChanged();
                }}
              />
            )}
            {trouble && <p className="problem">{trouble}</p>}
            {link?.notices.map((notice) => (
              <p key={notice} className="banner">
                SimpleFIN says: {notice}
              </p>
            ))}
            <nav className="tabs">
              {TABS.map(([id, name]) => (
                <button key={id} type="button" aria-current={tab === id ? "page" : undefined} onClick={() => setTab(id)}>
                  {name}
                </button>
              ))}
            </nav>
            {tab === "overview" && <Overview data={data} onFilter={show} onTab={setTab} />}
            {tab === "transactions" && (
              <Transactions data={data} filter={filter} onFilter={setFilter} onChanged={onChanged} />
            )}
            {tab === "budgets" && <Budgets data={data} onChanged={onChanged} />}
            {tab === "bills" && <Bills data={data} onFilter={show} />}
            {tab === "accounts" && <Accounts accounts={data.accounts} onChanged={onChanged} />}
          </>
        )}
      </main>
      {assistant && (
        <Assistant
          place="money"
          conversations={conversations}
          greeting="Ask about your money"
          suggestions={SUGGESTIONS}
          onCreated={onChatCreated}
          onExpand={onExpand}
          onClose={() => onAssistant(false)}
        />
      )}
    </div>
  );
}
