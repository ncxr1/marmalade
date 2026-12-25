// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import { connectBank, loadSample } from "./api";

const TOKEN_PAGE = "https://beta-bridge.simplefin.org/simplefin/create";

export function ConnectBank({ sample, onDone }: { sample: boolean; onDone: () => void }) {
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function run(job: () => Promise<unknown>) {
    setBusy(true);
    setProblem(null);
    try {
      await job();
      setToken("");
      onDone();
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="connect">
      <h2>Connect your bank</h2>
      <p>
        Marmalade reads your accounts through SimpleFIN, a paid service that connects to banks and brokerages in the US
        and Canada. It can only read. It can't move money, and Marmalade never sees your bank password.
      </p>
      <ol>
        <li>
          <a href={TOKEN_PAGE} target="_blank" rel="noreferrer">
            Open SimpleFIN
          </a>
          , sign in and add your banks.
        </li>
        <li>Make a new app connection there and copy its setup token.</li>
        <li>Paste it here. A token works once.</li>
      </ol>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void run(() => connectBank(token.trim()));
        }}
      >
        <input
          type="password"
          value={token}
          autoComplete="off"
          spellCheck={false}
          placeholder="Setup token"
          aria-label="SimpleFIN setup token"
          onChange={(event) => setToken(event.target.value)}
        />
        <button type="submit" className="button primary" disabled={busy || !token.trim()}>
          {busy ? "Connecting…" : "Connect"}
        </button>
      </form>
      {busy && <p className="dim">The first sync brings in about a year and can take a minute.</p>}
      {problem && <p className="problem">{problem}</p>}
      {!sample && (
        <p className="dim">
          Just looking?{" "}
          <button type="button" className="text-button" disabled={busy} onClick={() => void run(loadSample)}>
            Fill it with sample data
          </button>
        </p>
      )}
    </div>
  );
}
