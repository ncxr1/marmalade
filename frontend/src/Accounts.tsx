// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import { changeAccount } from "./api";
import type { Account, AccountKind } from "./api";
import { Icon } from "./icons";
import { money as format } from "./format";
import { useHidden } from "./privacy";
import { Dialog, Switch } from "./ui";

export const KINDS: readonly (readonly [AccountKind, string])[] = [
  ["cash", "Checking and cash"],
  ["savings", "Savings"],
  ["investment", "Investments"],
  ["credit", "Credit cards"],
  ["loan", "Loans"],
  ["other", "Other"],
];

function EditAccount({ account, onClose, onChanged }: { account: Account; onClose: () => void; onChanged: () => void }) {
  const [name, setName] = useState(account.name);
  const [kind, setKind] = useState(account.kind);
  const [owed, setOwed] = useState(account.owed);
  const [hidden, setHidden] = useState(account.hidden);
  const [problem, setProblem] = useState<string | null>(null);
  const save = async () => {
    try {
      await changeAccount(account.id, {
        ...(name.trim() && name.trim() !== account.name ? { name: name.trim() } : {}),
        ...(kind !== account.kind ? { kind } : {}),
        ...(owed !== account.owed ? { owed } : {}),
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
          <select value={kind} onChange={(event) => setKind(event.target.value as AccountKind)}>
            {KINDS.map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="line">
          <span>
            The balance is money I owe
            <small>For a bank that sends debt as a plain number</small>
          </span>
          <Switch label="The balance is money I owe" checked={owed} onChange={setOwed} />
        </label>
        <label className="line">
          <span>
            Hide this account
            <small>Leaves it out of every total, and the assistant can't see it</small>
          </span>
          <Switch label="Hide this account" checked={hidden} onChange={setHidden} />
        </label>
        {problem && <p className="problem">{problem}</p>}
        <footer>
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
  const hide = useHidden();
  const row = (account: Account) => (
    <li key={account.id}>
      <button type="button" onClick={() => setEditing(account)} title="Edit">
        <span>
          {account.name}
          <Icon name="edit" size={14} />
          <small>{account.institution}</small>
        </span>
        <b>{hide ? "••••" : format(account.balance, account.currency)}</b>
      </button>
    </li>
  );
  const hidden = accounts.filter((a) => a.hidden);
  return (
    <div className="accounts">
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
      {editing && <EditAccount account={editing} onClose={() => setEditing(null)} onChanged={onChanged} />}
    </div>
  );
}
