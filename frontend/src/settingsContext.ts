// SPDX-License-Identifier: AGPL-3.0-or-later
import { createContext, useContext } from "react";

import type { Engine, Everything, Settings } from "./api";

export type Section = "general" | "chat" | "model" | "hardware" | "sources" | "finance" | "data";

export interface SettingsStore {
  all: Everything | null; // null until the first answer
  engine: Engine | null;
  error: string | null;
  change: (patch: Partial<Settings>) => Promise<void>;
  refresh: () => Promise<void>;
  open: (section: Section) => void;
}

export const SettingsContext = createContext<SettingsStore | null>(null);

export function useSettings(): SettingsStore {
  const store = useContext(SettingsContext);
  if (!store) throw new Error("useSettings needs a SettingsContext");
  return store;
}
