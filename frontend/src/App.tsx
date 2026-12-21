// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from "react";

type Status = "checking" | "connected" | "unreachable";

export function App() {
  const [status, setStatus] = useState<Status>("checking");

  useEffect(() => {
    fetch("/api/health")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((d: { status: string }) => setStatus(d.status === "ok" ? "connected" : "unreachable"))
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
