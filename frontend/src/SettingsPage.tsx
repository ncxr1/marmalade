// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from "react";

import { getSettings, saveSettings } from "./api";
import type { EngineStatus, Settings, SettingsView } from "./api";
import { SECTIONS } from "./settingsSections";
import type { Section } from "./settingsSections";

interface Props {
  section: Section;
  engine: EngineStatus;
}

export function SettingsPage({ section, engine }: Props) {
  const [view, setView] = useState<SettingsView | null>(null);
  const [draft, setDraft] = useState<Settings | null>(null);
  const [state, setState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    getSettings()
      .then((loaded) => {
        setView(loaded);
        setDraft(loaded.settings);
      })
      .catch(() => setFailed(true));
  }, []);

  const title = SECTIONS.find(([id]) => id === section)?.[1] ?? "Settings";

  if (failed) {
    return (
      <section className="chat settings">
        <header className="topbar">
          <h1>{title}</h1>
        </header>
        <div className="scroller">
          <div className="page">
            <p className="error">
              Couldn't load settings. The app is probably still running an older version. Stop it
              with Ctrl+C, run ./start again, then reload this page.
            </p>
          </div>
        </div>
      </section>
    );
  }

  if (!view || !draft) return <section className="chat settings" />;

  const changed = JSON.stringify(draft) !== JSON.stringify(view.settings);
  const update = (patch: Partial<Settings>) => {
    setDraft({ ...draft, ...patch });
    setState("idle");
  };

  async function save() {
    if (!draft) return;
    setState("saving");
    try {
      const saved = await saveSettings(draft);
      setView(saved);
      setDraft(saved.settings);
      setState("saved");
    } catch {
      setState("error");
    }
  }

  return (
    <section className="chat settings">
      <header className="topbar">
        <h1>{title}</h1>
      </header>
      <div className="scroller">
        <div className="page">
          {section === "model" && (
            <>
              <div className="row">
                <div className="label">
                  <strong>Temperature</strong>
                  <span>Lower is more focused and repeatable. Higher is more creative.</span>
                </div>
                <div className="control slider">
                  <input
                    type="range"
                    min={0}
                    max={1.5}
                    step={0.05}
                    value={draft.temperature}
                    onChange={(event) => update({ temperature: Number(event.target.value) })}
                  />
                  <output>{draft.temperature.toFixed(2)}</output>
                </div>
              </div>
              <div className="row">
                <div className="label">
                  <strong>Thinking</strong>
                  <span>Let reasoning models think before they answer. Much slower.</span>
                </div>
                <label className="switch">
                  <input
                    type="checkbox"
                    checked={draft.thinking}
                    onChange={(event) => update({ thinking: event.target.checked })}
                  />
                  <span />
                </label>
              </div>
              <div className="row stacked">
                <div className="label">
                  <strong>System prompt</strong>
                  <span>Instructions sent at the start of every chat.</span>
                </div>
                <textarea
                  value={draft.system_prompt}
                  onChange={(event) => update({ system_prompt: event.target.value })}
                />
                {draft.system_prompt !== view.defaults.system_prompt && (
                  <button
                    type="button"
                    className="link"
                    onClick={() => update({ system_prompt: view.defaults.system_prompt })}
                  >
                    Reset to default
                  </button>
                )}
              </div>
            </>
          )}

          {section === "engine" && (
            <>
              <div className="row">
                <div className="label">
                  <strong>Status</strong>
                  <span>{engine.online ? (engine.model ?? "Running") : "Nothing is answering at this address."}</span>
                </div>
                <span className={engine.online ? "pill good" : "pill bad"}>
                  {engine.online ? "Running" : "Not reachable"}
                </span>
              </div>
              <div className="row">
                <div className="label">
                  <strong>Engine address</strong>
                  <span>Where llama.cpp or Strata is listening.</span>
                </div>
                <input
                  className="control text"
                  value={draft.engine_url}
                  onChange={(event) => update({ engine_url: event.target.value })}
                  spellCheck={false}
                />
              </div>
            </>
          )}

          {section === "data" && (
            <div className="row">
              <div className="label">
                <strong>Stored on this computer</strong>
                <span>Your chats and settings live in this folder. Nothing is sent anywhere.</span>
              </div>
              <code className="control path">{view.data_dir}</code>
            </div>
          )}

          {section !== "data" && (
            <div className="savebar">
              {state === "saved" && !changed && <span className="note">Saved</span>}
              {state === "error" && <span className="note bad">Could not save. Check the values.</span>}
              <button
                type="button"
                className="save"
                disabled={!changed || state === "saving"}
                onClick={() => void save()}
              >
                Save
              </button>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
