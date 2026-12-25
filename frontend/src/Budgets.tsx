// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import { setBudget } from "./api";
import type { MoneyOverview } from "./api";
import { Icon } from "./icons";
import { useMoney } from "./privacy";

const NOT_BUDGETED = new Set(["Income", "Transfers", "Investments"]);

/** What a category usually costs in a month: the middle of the last full months. */
export function usual(data: MoneyOverview, category: string): number {
  const amounts = data.months
    .filter((m) => !m.partial)
    .slice(-6)
    .map((m) => m.categories.find((c) => c.category === category)?.amount ?? 0)
    .sort((a, b) => a - b);
  if (!amounts.length) return 0;
  const middle = Math.floor(amounts.length / 2);
  return amounts.length % 2 ? amounts[middle] : (amounts[middle - 1] + amounts[middle]) / 2;
}

export function Budgets({ data, onChanged }: { data: MoneyOverview; onChanged: () => void }) {
  const money = useMoney(data.totals.currency);
  const [problem, setProblem] = useState<string | null>(null);
  const spent = new Map(data.months.at(-1)?.categories.map((c) => [c.category, c.amount]));
  const limits = new Map(data.budgets.map((b) => [b.category, b.monthly]));
  const rows = data.categories
    .filter((name) => !NOT_BUDGETED.has(name))
    .map((name) => ({ name, limit: limits.get(name) ?? 0, spent: spent.get(name) ?? 0, usual: usual(data, name) }))
    .filter((row) => row.limit || row.spent > 0 || row.usual > 0)
    .sort((a, b) => Number(Boolean(b.limit)) - Number(Boolean(a.limit)) || b.usual - a.usual);

  const save = (category: string, text: string) => {
    const amount = Number(text.replace(/[^\d.]/g, ""));
    if (amount === (limits.get(category) ?? 0)) return;
    setProblem(null);
    void setBudget(category, amount || null)
      .then(onChanged)
      .catch((error: Error) => setProblem(error.message));
  };

  const total = rows.reduce((sum, row) => sum + row.limit, 0);
  const used = rows.reduce((sum, row) => sum + (row.limit ? row.spent : 0), 0);
  return (
    <section className="budgets">
      <p className="dim">
        {total
          ? `${money(used, 0)} of ${money(total, 0)} budgeted this month is spent.`
          : "Set a monthly limit for a category to see how this month is going against it."}
      </p>
      {problem && <p className="problem">{problem}</p>}
      <ul>
        {rows.map((row) => {
          const share = row.limit ? row.spent / row.limit : 0;
          const over = row.limit > 0 && row.spent > row.limit;
          return (
            <li key={row.name}>
              <div className="budget-text">
                <h3>{row.name}</h3>
                <p className={over ? "over" : ""}>
                  {over && <Icon name="warning" size={14} />}
                  {row.limit
                    ? over
                      ? `${money(row.spent - row.limit)} over`
                      : `${money(row.limit - row.spent)} left`
                    : `Usually ${money(row.usual, 0)} a month`}
                </p>
              </div>
              {row.limit > 0 ? (
                <div className="meter" role="img" aria-label={`${Math.round(share * 100)}% used`}>
                  <i className={over ? "over" : share > 0.85 ? "near" : ""} style={{ width: `${Math.min(100, share * 100)}%` }} />
                </div>
              ) : (
                <span />
              )}
              <div className="budget-limit">
                <span>{money(row.spent)}{row.limit ? " of" : ""}</span>
                <input
                  key={row.limit}
                  type="text"
                  inputMode="decimal"
                  defaultValue={row.limit || ""}
                  placeholder="No limit"
                  aria-label={`Monthly limit for ${row.name}`}
                  onBlur={(event) => save(row.name, event.target.value)}
                  onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
                />
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
