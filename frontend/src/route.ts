// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useSyncExternalStore } from "react";

export type Route =
  | { page: "chat"; id: string | null }
  | { page: "project"; id: string }
  | { page: "money" }
  | { page: "portfolio" };

export function parseRoute(hash: string): Route {
  const [page, id] = hash.replace(/^#\/?/, "").split("/");
  if (page === "money" || page === "portfolio") return { page };
  if (page === "project" && id) return { page, id };
  return { page: "chat", id: page === "chat" && id ? id : null };
}

export const routeHash = (route: Route) =>
  "id" in route ? (route.id ? `#/${route.page}/${route.id}` : "#/") : `#/${route.page}`;

const subscribe = (listener: () => void) => {
  window.addEventListener("hashchange", listener);
  return () => window.removeEventListener("hashchange", listener);
};

/** Where the user is, kept in the address so that back and reload work. */
export function useRoute(): [Route, (route: Route) => void] {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  const go = useCallback((route: Route) => {
    window.location.hash = routeHash(route);
  }, []);
  return [parseRoute(hash), go];
}
