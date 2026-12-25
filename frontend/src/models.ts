// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Engine, Everything } from "./api";

/** A model's name without the way its file was packed. */
export const pretty = (name: string) => name.replace(/[-_.]?(UD-)?I?Q\d+(_\w+)*$/i, "").replace(/[-_]/g, " ");

/** The models an engine offers as [id, name]. Two with the same name go by their full id. */
export function offered(offers: Everything["engine_offers"]): [string, string][] {
  const names = offers.map((offer) => pretty(offer.name));
  return offers.map((offer, n) => [
    offer.id,
    names.indexOf(names[n]) === names.lastIndexOf(names[n]) ? names[n] : offer.id,
  ]);
}

/** Whether the chosen model can think first. Undefined: it doesn't say. */
export function canThink(all: Everything): boolean | undefined {
  const found =
    all.settings.engine_source === "external"
      ? all.engine_offers.find((model) => model.id === all.engine_model)
      : all.models.find((model) => model.file === all.model_file);
  return found?.thinking ?? undefined;
}

/** What to call the model at the top of the chat, and what it is doing. */
export function describe(engine: Engine | null, all: Everything | null): { name: string; hint: string } {
  if (!engine || !all) return { name: "Marmalade", hint: "" };
  if (all.settings.engine_source === "external") {
    const name = engine.model ?? (engine.state === "running" ? null : all.settings.engine_model);
    if (engine.state === "running") return { name: name ? pretty(name) : "Choose a model", hint: "" };
    return { name: name ? pretty(name) : "Model", hint: all.engine_away ? "not connected" : "not running" };
  }
  const name = all.models.find((m) => m.file === all.model_file)?.name ?? engine.model;
  if (!name) return { name: all.models.length ? "Choose a model" : "No model yet", hint: "" };
  const hint = { running: "", loading: "loading", stopped: "", failed: "stopped by itself" }[engine.state];
  return { name: pretty(name), hint };
}

/** An address without the parts that are always the same. */
export const place = (url: string) => url.replace(/^https?:\/\//, "").replace(/\/v1$/, "");
