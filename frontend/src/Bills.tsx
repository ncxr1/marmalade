// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from "react";

import { getPayees, saveBill } from "./api";
import type { MoneyOverview, Payee, Recurring, TransactionFilter } from "./api";
import { MISSING, amountFrom, isoDay, longDate } from "./format";
import { useMoney } from "./privacy";
import { Dialog, IconButton, Select } from "./ui";

const OFTEN: readonly (readonly [string, string])[] = [
  ["weekly", "Weekly"],
  ["every two weeks", "Every two weeks"],
  ["monthly", "Monthly"],
  ["quarterly", "Every three months"],
  ["yearly", "Yearly"],
];

function often(cadence: string): string {
  if (cadence === "once") return "Once so far";
  return OFTEN.find(([one]) => one === cadence)?.[1] ?? "Varies";
}

/** The next year of days, to pick a due date from. */
function comingDays(): [string, string][] {
  const today = new Date();
  return Array.from({ length: 366 }, (_, ahead) => {
    const iso = isoDay(new Date(today.getFullYear(), today.getMonth(), today.getDate() + ahead));
    return [iso, longDate(iso)];
  });
}

function BillDialog({
  bill,
  currency,
  onClose,
  onChanged,
}: {
  bill: Recurring | null;
  currency: string;
  onClose: () => void;
  onChanged: () => void;
}) {
  const money = useMoney(currency);
  const [payees, setPayees] = useState<Payee[]>([]);
  const [picked, setPicked] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [cadence, setCadence] = useState(bill?.choice.cadence ?? "");
  const [amount, setAmount] = useState(bill?.choice.amount ? String(bill.choice.amount) : "");
  const [due, setDue] = useState(bill?.choice.due ? (bill.next ?? "") : "");
  const [problem, setProblem] = useState<string | null>(null);
  // Typed in: no payment stands behind it, so there is nothing to go by.
  const typed = bill ? bill.last === null : picked === "";

  useEffect(() => {
    if (bill) return;
    void getPayees()
      .then(setPayees)
      .catch((error: Error) => setProblem(error.message));
  }, [bill]);

  const send = async (change: Parameters<typeof saveBill>[0]) => {
    try {
      await saveBill(change);
      onChanged();
      onClose();
    } catch (error) {
      setProblem((error as Error).message);
    }
  };
  const save = () => {
    const merchant = bill?.merchant ?? (picked || name.trim());
    const value = amount.trim() ? amountFrom(amount) : null;
    if (!merchant) return setProblem("Choose who it's paid to.");
    if (amount.trim() && !(value !== null && value > 0)) return setProblem("That amount isn't a number above zero.");
    if (typed && (value === null || !cadence)) return setProblem("Say how much it is and how often.");
    void send({ merchant, cadence: cadence || null, amount: value, due: due || null });
  };
  const fromPayments = "From your payments";
  return (
    <Dialog title={bill ? "Change recurring payment" : "Add recurring payment"} className="edit-account" onClose={onClose}>
      <h2>{bill ? bill.merchant : "Add recurring payment"}</h2>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          save();
        }}
      >
        {!bill && (
          <label>
            Paid to
            <Select
              label="Paid to"
              value={picked}
              options={[
                ["", "Someone not in my transactions"],
                ...payees.map((p) => [p.merchant, `${p.merchant} · ${money(p.amount)}`] as const),
              ]}
              onChange={setPicked}
            />
          </label>
        )}
        {!bill && picked === "" && (
          <label>
            Name
            <input type="text" value={name} maxLength={60} onChange={(event) => setName(event.target.value)} />
          </label>
        )}
        <label>
          How often
          <Select
            label="How often"
            value={cadence}
            options={typed ? OFTEN : [["", fromPayments], ...OFTEN]}
            onChange={setCadence}
          />
        </label>
        <label>
          Amount
          <input
            type="text"
            inputMode="decimal"
            value={amount}
            placeholder={typed ? "0.00" : fromPayments}
            onChange={(event) => setAmount(event.target.value)}
          />
        </label>
        <label>
          Next due
          <Select
            label="Next due"
            value={due}
            options={[["", typed ? "Not set" : fromPayments], ...comingDays()]}
            onChange={setDue}
          />
        </label>
        {problem && <p className="problem">{problem}</p>}
        <footer>
          {bill && (
            <button type="button" className="text-button remove" onClick={() => void send({ merchant: bill.merchant, wanted: false })}>
              Remove from recurring
            </button>
          )}
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="button primary">
            Save
          </button>
        </footer>
      </form>
    </Dialog>
  );
}

export function Bills({
  data,
  onFilter,
  onChanged,
}: {
  data: MoneyOverview;
  onFilter: (filter: TransactionFilter) => void;
  onChanged: () => void;
}) {
  const money = useMoney(data.totals.currency);
  const [editing, setEditing] = useState<Recurring | "new" | null>(null);
  const monthly = data.recurring.reduce((sum, r) => sum + r.monthly, 0);
  const count = data.recurring.length;
  return (
    <>
      <div className="list-head">
        <p className="dim">
          {count
            ? `${count} recurring ${count === 1 ? "payment" : "payments"}, about ${money(monthly)} a month.`
            : "Utilities, subscriptions and anything paid regularly show up here."}
        </p>
        <button type="button" className="button" onClick={() => setEditing("new")}>
          Add recurring
        </button>
      </div>
      {count > 0 && (
        <table className="wide">
          <thead>
            <tr>
              <th>Merchant</th>
              <th className="minor">Category</th>
              <th className="minor">How often</th>
              <th>Next expected</th>
              <th className="number">Amount</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.recurring.map((r) => (
              <tr key={r.merchant}>
                <td>
                  {r.last ? (
                    <button type="button" className="text-button plain" onClick={() => onFilter({ search: r.merchant, category: "", period: "" })}>
                      {r.merchant}
                    </button>
                  ) : (
                    r.merchant
                  )}
                  {r.was !== null && <em className="tag">Was {money(r.was)}</em>}
                </td>
                <td className="minor">{r.category || MISSING}</td>
                <td className="minor">{often(r.cadence)}</td>
                <td className="nowrap">{r.next ? longDate(r.next) : MISSING}</td>
                <td className="number">{money(r.amount)}</td>
                <td className="row-action">
                  <IconButton icon="edit" size={14} label={`Change ${r.merchant}`} onClick={() => setEditing(r)} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {editing && (
        <BillDialog
          bill={editing === "new" ? null : editing}
          currency={data.totals.currency}
          onClose={() => setEditing(null)}
          onChanged={onChanged}
        />
      )}
    </>
  );
}
