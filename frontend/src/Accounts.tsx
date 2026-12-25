// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import { addAccount, changeAccount, removeAccount } from "./api";
import type { Account, AccountKind } from "./api";
import { Icon } from "./icons";
import { amountFrom, money as format } from "./format";
import { useHidden } from "./privacy";
import { Dialog, Select, Switch } from "./ui";

export const KINDS: readonly (readonly [AccountKind, string])[] = [
  ["cash", "Checking and cash"],
  ["savings", "Savings"],
  ["investment", "Investments"],
  ["credit", "Credit cards"],
  ["loan", "Loans"],
  ["other", "Other"],
];
const DEBTS: readonly AccountKind[] = ["credit", "loan"];

function BalanceField({ kind, value, onChange }: { kind: AccountKind; value: string; onChange: (value: string) => void }) {
  return (
    <label>
      {DEBTS.includes(kind) ? "Amount you owe" : "Balance"}
      <input type="text" inputMode="decimal" value={value} placeholder="0.00" onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}

/** For a bank or lender that can't be connected. */
export function AddAccount({ onClose, onChanged }: { onClose: () => void; onChanged: () => void }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<AccountKind>("loan");
  const [balance, setBalance] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const save = async () => {
    const amount = amountFrom(balance);
    if (!name.trim() || amount === null) return setProblem("Give it a name and a balance.");
    try {
      await addAccount({ name: name.trim(), kind, balance: amount });
      onChanged();
      onClose();
    } catch (error) {
      setProblem((error as Error).message);
    }
  };
  return (
    <Dialog title="Add account" className="edit-account" onClose={onClose}>
      <h2>Add account</h2>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        <label>
          Name
          <input type="text" value={name} maxLength={80} onChange={(event) => setName(event.target.value)} />
        </label>
        <label>
          Type
          <Select label="Type" value={kind} options={KINDS} onChange={setKind} />
        </label>
        <BalanceField kind={kind} value={balance} onChange={setBalance} />
        <p className="dim note">You keep this balance up to date yourself.</p>
        {problem && <p className="problem">{problem}</p>}
        <footer>
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="button primary">
            Add
          </button>
        </footer>
      </form>
    </Dialog>
  );
}

function EditAccount({ account, onClose, onChanged }: { account: Account; onClose: () => void; onChanged: () => void }) {
  const [name, setName] = useState(account.name);
  const [kind, setKind] = useState(account.kind);
  const [owed, setOwed] = useState(account.owed);
  const [hidden, setHidden] = useState(account.hidden);
  const shown = DEBTS.includes(account.kind) ? Math.abs(account.balance) : account.balance;
  const [balance, setBalance] = useState(String(shown));
  const [sure, setSure] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const remove = async () => {
    try {
      await removeAccount(account.id);
      onChanged();
      onClose();
    } catch (error) {
      setProblem((error as Error).message);
    }
  };
  const save = async () => {
    const amount = account.by_hand ? amountFrom(balance) : shown;
    if (amount === null) return setProblem("That balance isn't a number.");
    try {
      await changeAccount(account.id, {
        ...(name.trim() && name.trim() !== account.name ? { name: name.trim() } : {}),
        ...(kind !== account.kind ? { kind } : {}),
        ...(owed !== account.owed && !account.by_hand ? { owed } : {}),
        ...(amount !== shown ? { balance: amount } : {}),
        ...(hidden !== account.hidden ? { hidden } : {}),
      });
      onChanged();
      onClose();
    } catch (error) {
      setProblem((error as Error).message);
    }
  };
  return (
    <Dialog title="Edit account" className="edit-account" onClose={onClose}>
      <h2>Edit account</h2>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        <label>
          Name
          <input type="text" value={name} maxLength={80} onChange={(event) => setName(event.target.value)} />
        </label>
        <label>
          Type
          <Select label="Type" value={kind} options={KINDS} onChange={setKind} />
        </label>
        {account.by_hand ? (
          <BalanceField kind={kind} value={balance} onChange={setBalance} />
        ) : (
          <label className="line">
            <span>
              The balance is money I owe
              <small>For a bank that sends debt as a plain number</small>
            </span>
            <Switch label="The balance is money I owe" checked={owed} onChange={setOwed} />
          </label>
        )}
        <label className="line">
          <span>
            Hide this account
            <small>Leaves it out of every total, and the assistant can't see it</small>
          </span>
          <Switch label="Hide this account" checked={hidden} onChange={setHidden} />
        </label>
        {problem && <p className="problem">{problem}</p>}
        <footer>
          {account.by_hand &&
            (sure ? (
              <button type="button" className="button danger remove" onClick={() => void remove()}>
                Yes, delete it
              </button>
            ) : (
              <button type="button" className="text-button remove" onClick={() => setSure(true)}>
                Delete account
              </button>
            ))}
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

export function Accounts({ accounts, onChanged }: { accounts: Account[]; onChanged: () => void }) {
  const [editing, setEditing] = useState<Account | null>(null);
  const [adding, setAdding] = useState(false);
  const hide = useHidden();
  const row = (account: Account) => (
    <li key={account.id}>
      <button type="button" onClick={() => setEditing(account)} data-tip="Edit">
        <span>
          {account.name}
          <Icon name="edit" size={14} />
          <small>{account.institution}</small>
        </span>
        <b className={hide || !account.balance ? "" : account.balance > 0 ? "up" : "down"}>
          {hide ? "••••" : format(account.balance, account.currency)}
        </b>
      </button>
    </li>
  );
  const hidden = accounts.filter((a) => a.hidden);
  return (
    <div className="accounts">
      <div className="list-head">
        <button type="button" className="button" onClick={() => setAdding(true)}>
          Add account
        </button>
      </div>
      {KINDS.map(([kind, label]) => {
        const group = accounts.filter((a) => a.kind === kind && !a.hidden);
        return group.length ? (
          <section key={kind}>
            <h3>{label}</h3>
            <ul>{group.map(row)}</ul>
          </section>
        ) : null;
      })}
      {hidden.length > 0 && (
        <section className="hidden-accounts">
          <h3>Hidden</h3>
          <ul>{hidden.map(row)}</ul>
        </section>
      )}
      {adding && <AddAccount onClose={() => setAdding(false)} onChanged={onChanged} />}
      {editing && <EditAccount account={editing} onClose={() => setEditing(null)} onChanged={onChanged} />}
    </div>
  );
}
