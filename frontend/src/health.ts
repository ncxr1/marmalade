// SPDX-License-Identifier: AGPL-3.0-or-later
export type Status = "checking" | "connected" | "unreachable";

export function statusFromHealth(body: unknown): Status {
  if (typeof body === "object" && body !== null && "status" in body && body.status === "ok") {
    return "connected";
  }
  return "unreachable";
}
