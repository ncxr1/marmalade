// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from "react";

import { type Status, statusFromHealth } from "./health";

export function App() {
  const [status, setStatus] = useState<Status>("checking");

  useEffect(() => {
    fetch("/api/health")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((body: unknown) => setStatus(statusFromHealth(body)))
      .catch(() => setStatus("unreachable"));
  }, []);

  return (
    <main>
      <img src="/logo.svg" alt="Marmalade" width={96} height={96} />
      <h1>Marmalade</h1>
      <p>
        Backend: <strong data-status={status}>{status}</strong>
      </p>
    </main>
  );
}
