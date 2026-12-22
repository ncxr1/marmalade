// SPDX-License-Identifier: AGPL-3.0-or-later
export type Section = "general" | "model" | "llama.cpp" | "strata";

export interface MenuGroup {
  heading: string | null;
  items: { id: Section; label: string }[];
}

// Laid out like Jan's settings menu: plain pages first, then one page per engine.
export const MENU: MenuGroup[] = [
  {
    heading: null,
    items: [
      { id: "general", label: "General" },
      { id: "model", label: "Model" },
    ],
  },
  {
    heading: "Engines",
    items: [
      { id: "llama.cpp", label: "llama.cpp" },
      { id: "strata", label: "Strata" },
    ],
  },
];

export const isEngineSection = (section: Section): section is "llama.cpp" | "strata" =>
  section === "llama.cpp" || section === "strata";
