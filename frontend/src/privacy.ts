// SPDX-License-Identifier: AGPL-3.0-or-later
import { createContext, useContext } from "react";

import { HIDDEN, money } from "./format";

/** Whether amounts are hidden on screen, set in Settings or with the eye on each page. */
export const Hidden = createContext(false);
export const useHidden = () => useContext(Hidden);

/** Writes money, or dots while amounts are hidden. */
export function useMoney(currency = "USD") {
  const hidden = useHidden();
  return (value: number, digits = 2) => (hidden ? HIDDEN : money(value, currency, digits));
}
