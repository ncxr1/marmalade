// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe as group, expect, it } from "vitest";

import type { Engine, Everything } from "./api";
import { canThink, describe, offered, place, pretty } from "./models";
import { matching } from "./ui";

const offer = (id: string, thinking: boolean | null = null) => ({
  id,
  name: id.split("/").at(-1)!,
  context: null,
  tools: null,
  thinking,
});
const engine = (state: Engine["state"], model: string | null = null) => ({ state, model }) as Engine;
const outside = (engine_model: string | null, more: object = {}) =>
  ({
    settings: { engine_source: "external", engine_model },
    engine_model,
    engine_offers: [offer("a/Big-One", true), offer("b/Plain-One", false), offer("c/Quiet-One")],
    engine_away: "one.example",
    models: [],
    ...more,
  }) as unknown as Everything;

group("models", () => {
  it("names them without how they were packed", () => {
    expect(pretty("Some-Model-7B-Q4_K_M")).toBe("Some Model 7B");
    expect(pretty("Digby-Dart-1")).toBe("Digby Dart 1");
  });

  it("tells two with the same name apart", () => {
    expect(offered([offer("x/Same"), offer("y/Same"), offer("z/Other-One")])).toEqual([
      ["x/Same", "x/Same"],
      ["y/Same", "y/Same"],
      ["z/Other-One", "Other One"],
    ]);
  });

  it("knows which can think, from the model that is used", () => {
    expect(["a/Big-One", "b/Plain-One", "c/Quiet-One", null].map((id) => canThink(outside(id)))).toEqual([
      true,
      false,
      undefined,
      undefined,
    ]);
  });

  it("says what stands at the top of a chat", () => {
    expect(describe(engine("running", "Big-One"), outside("a/Big-One"))).toEqual({ name: "Big One", hint: "" });
    expect(describe(engine("running"), outside(null)).name).toBe("Choose a model");
    expect(describe(engine("stopped"), outside("Big-One"))).toEqual({ name: "Big One", hint: "not connected" });
    expect(describe(engine("stopped"), outside(null, { engine_away: null }))).toEqual({
      name: "Model",
      hint: "not running",
    });
  });

  it("shortens addresses", () => {
    expect(place("https://api.one.example/v1")).toBe("api.one.example");
    expect(place("http://127.0.0.1:8089/v1")).toBe("127.0.0.1:8089");
    expect(place("https://one.example/v1beta/openai")).toBe("one.example/v1beta/openai");
  });

  it("finds names by any of the words in them", () => {
    const names = ["Big One", "Big Two", "Small One"];
    expect(matching(names, String, "one big")).toEqual(["Big One"]);
    expect(matching(names, String, "  ")).toBe(names);
  });
});
