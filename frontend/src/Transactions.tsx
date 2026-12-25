// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useState } from "react";

import { getTransactions, setCategory } from "./api";
import type { MoneyOverview, Transaction, TransactionFilter } from "./api";
import { MISSING, download, longDate, monthName, toCsv } from "./format";
import { Icon } from "./icons";
import { useMoney } from "./privacy";

interface Offer {
  transaction: Transaction;
  category: string;
}

export function Transactions({
  data,
  filter,
  onFilter,
  onChanged,
}: {
  data: MoneyOverview;
  filter: TransactionFilter;
  onFilter: (filter: TransactionFilter) => void;
  onChanged: () => void;
}) {
  const [page, setPage] = useState<{ items: Transaction[]; count: number; total: number } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [offer, setOffer] = useState<Offer | null>(null);
  const [search, setSearch] = useState(filter.search);
  const currency = data.totals.currency;
  const money = useMoney(currency);

  const load = useCallback(
    () =>
      getTransactions(filter)
        .then(setPage)
        .catch((error: Error) => setProblem(error.message)),
    [filter],
  );
  useEffect(() => void load(), [load, data.connection?.last_sync]);
  useEffect(() => {
    if (search === filter.search) return;
    const timer = setTimeout(() => onFilter({ ...filter, search }), 200);
    return () => clearTimeout(timer);
  }, [search, filter, onFilter]);

  const more = () =>
    void getTransactions(filter, page?.items.length).then(
      (next) => page && setPage({ ...next, items: [...page.items, ...next.items] }),
    );

  async function choose(transaction: Transaction, category: string, every: boolean) {
    try {
      await setCategory(transaction.id, category, every);
      setOffer(every ? null : { transaction, category });
      await load();
      onChanged();
    } catch (error) {
      setProblem((error as Error).message);
    }
  }

  const save = () =>
    void getTransactions(filter, 0, 5000).then(({ items }) =>
      download(
        "Transactions",
        toCsv(
          ["Date", "Merchant", "Description", "Category", "Account", "Amount"],
          items.map((t) => [t.date, t.merchant, t.description, t.category, t.account, t.amount]),
        ),
      ),
    );

  const months = [...data.months].reverse();
  const filtered = filter.search || filter.category || filter.month || filter.account !== undefined;
  return (
    <div className="transactions">
      <div className="filters">
        <input
          type="search"
          value={search}
          placeholder="Search transactions"
          aria-label="Search transactions"
          onChange={(event) => setSearch(event.target.value)}
        />
        <select
          aria-label="Category"
          value={filter.category}
          onChange={(event) => onFilter({ ...filter, category: event.target.value })}
        >
          <option value="">All categories</option>
          {data.categories.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
        <select
          aria-label="Month"
          value={filter.month}
          onChange={(event) => onFilter({ ...filter, month: event.target.value })}
        >
          <option value="">All months</option>
          {months.map(({ month }) => (
            <option key={month} value={month}>
              {monthName(month)}
            </option>
          ))}
        </select>
        <select
          aria-label="Account"
          value={filter.account ?? ""}
          onChange={(event) =>
            onFilter({ ...filter, account: event.target.value ? Number(event.target.value) : undefined })
          }
        >
          <option value="">All accounts</option>
          {data.accounts
            .filter((a) => !a.hidden)
            .map((account) => (
              <option key={account.id} value={account.id}>
                {account.name}
              </option>
            ))}
        </select>
        <button type="button" className="icon-button" title="Save as CSV" aria-label="Save as CSV" onClick={save}>
          <Icon name="download" />
        </button>
      </div>
      {problem && <p className="problem">{problem}</p>}
      {offer && (
        <p className="offer" role="status">
          Put every {offer.transaction.merchant} transaction in {offer.category}, from now on too?{" "}
          <button type="button" className="text-button" onClick={() => void choose(offer.transaction, offer.category, true)}>
            Yes, all of them
          </button>
          <button type="button" className="text-button" onClick={() => setOffer(null)}>
            Just this one
          </button>
        </p>
      )}
      {page && filtered && page.count > 0 && (
        <p className="dim">
          {page.count.toLocaleString("en-US")} transactions, {money(page.total)} in total
        </p>
      )}
      {page && !page.count && <p className="dim">No transactions match.</p>}
      {page && page.count > 0 && (
        <table className="wide">
          <thead>
            <tr>
              <th className="date">Date</th>
              <th>Merchant</th>
              <th>Category</th>
              <th className="account">Account</th>
              <th className="number">Amount</th>
            </tr>
          </thead>
          <tbody>
            {page.items.map((t) => (
              <tr key={t.id}>
                <td className="date">{longDate(t.date)}</td>
                <td title={t.description}>
                  {t.merchant || MISSING}
                  {t.pending && <em className="tag">Pending</em>}
                </td>
                <td>
                  <select
                    className="quiet"
                    aria-label={`Category for ${t.merchant}`}
                    value={t.category}
                    onChange={(event) => void choose(t, event.target.value, false)}
                  >
                    {data.categories.map((name) => (
                      <option key={name}>{name}</option>
                    ))}
                  </select>
                </td>
                <td className="account">{t.account}</td>
                <td className={`number ${t.amount > 0 ? "in" : ""}`}>
                  {t.amount > 0 ? "+" : ""}
                  {money(t.amount)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {page && page.items.length < page.count && (
        <button type="button" className="button" onClick={more}>
          Show more
        </button>
      )}
    </div>
  );
}
