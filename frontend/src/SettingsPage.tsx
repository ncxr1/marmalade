// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from "react";

import { getSettings, listEngines, saveSettings, startEngine, stopEngine } from "./api";
import type { EngineList, EngineStatus, Settings, SettingsView } from "./api";
import { SECTIONS } from "./settingsSections";
import type { Section } from "./settingsSections";

interface Props {
  section: Section;
  engine: EngineStatus;
  onEngineChanged: () => void;
}

const gigabytes = (bytes: number) => `${(bytes / 1024 ** 3).toFixed(1)} GB`;

export function SettingsPage({ section, engine, onEngineChanged }: Props) {
  const [view, setView] = useState<SettingsView | null>(null);
  const [draft, setDraft] = useState<Settings | null>(null);
  const [state, setState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [failed, setFailed] = useState(false);
  const [list, setList] = useState<EngineList | null>(null);
  const [pick, setPick] = useState<{ engine: string; model: string; device: "gpu" | "cpu" } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [listFailed, setListFailed] = useState(false);

  useEffect(() => {
    getSettings()
      .then((loaded) => {
        setView(loaded);
        setDraft(loaded.settings);
      })
      .catch(() => setFailed(true));
  }, []);

  useEffect(() => {
    if (section !== "engine") return;
    listEngines()
      .then((loaded) => {
        setListFailed(false);
        setList(loaded);
        setPick((current) => {
          if (current) return current;
          const model = loaded.models.find((m) => m.file === loaded.model_file) ?? loaded.models[0];
          return { engine: loaded.engine, model: model?.file ?? "", device: loaded.device };
        });
      })
      .catch(() => setListFailed(true));
  }, [section, engine.state]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setProblem(null);
    try {
      await action();
      onEngineChanged();
    } catch (caught) {
      setProblem(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }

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

  const statusText =
    engine.state === "running"
      ? (engine.model ?? "Running")
      : engine.state === "loading"
        ? "Loading the model, this takes a few seconds."
        : engine.state === "failed"
          ? (engine.error ?? "The engine stopped.")
          : "No engine is running.";

  return (
    <section className="chat settings">
      <header className="topbar">
        <h1>Settings</h1>
      </header>
      <div className="scroller">
        <div className="page">
          {section === "model" && (
            <>
              <div className="card">
                <h2>Model</h2>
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
              </div>
              <div className="card">
                <h2>System prompt</h2>
                <div className="row stacked">
                  <div className="label">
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
              </div>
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
            </>
          )}

          {section === "engine" && listFailed && (
            <p className="error">
              Couldn't load the engine list. The app is probably still running an older version.
              Stop it with Ctrl+C, run ./start again, then reload this page.
            </p>
          )}

          {section === "engine" && list && pick && (
            <>
              <div className="card">
                <h2>Engine</h2>
                <div className="row">
                  <div className="label">
                    <strong>Status</strong>
                    <span>{statusText}</span>
                  </div>
                  <span className={`pill ${engine.state}`}>
                    {{ running: "Running", loading: "Loading", stopped: "Stopped", failed: "Failed" }[engine.state]}
                  </span>
                </div>
                <div className="row">
                  <div className="label">
                    <strong>Engine</strong>
                    <span>Only one runs at a time. Starting one stops the other.</span>
                  </div>
                  <div className="segmented">
                    {list.engines.map((option) => (
                      <button
                        key={option.id}
                        type="button"
                        className={pick.engine === option.id ? "on" : ""}
                        disabled={!option.ready}
                        title={option.note ?? undefined}
                        onClick={() => setPick({ ...pick, engine: option.id })}
                      >
                        {option.name}
                      </button>
                    ))}
                  </div>
                </div>
                {list.engines
                  .filter((option) => !option.ready)
                  .map((option) => (
                    <p className="aside" key={option.id}>
                      {option.name}: {option.note}
                    </p>
                  ))}
                <div className="row">
                  <div className="label">
                    <strong>Run on</strong>
                    <span>The graphics card is much faster. The CPU works if a model is too big for it.</span>
                  </div>
                  <div className="segmented">
                    {(["gpu", "cpu"] as const).map((device) => (
                      <button
                        key={device}
                        type="button"
                        className={pick.device === device ? "on" : ""}
                        onClick={() => setPick({ ...pick, device })}
                      >
                        {device === "gpu" ? "Graphics card" : "CPU"}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="row">
                  <div className="label">
                    <strong>Engine address</strong>
                    <span>Where the engine listens. Change only if you know you need to.</span>
                  </div>
                  <div className="inline">
                    <input
                      className="control text"
                      value={draft.engine_url}
                      onChange={(event) => update({ engine_url: event.target.value })}
                      spellCheck={false}
                    />
                    <button
                      type="button"
                      className="save"
                      disabled={!changed || state === "saving"}
                      onClick={() => void save()}
                    >
                      Save
                    </button>
                  </div>
                </div>
              </div>

              <div className="card">
                <h2>Models</h2>
                {problem && <p className="problem-line">{problem}</p>}
                {list.models.length === 0 && (
                  <p className="aside">No model files found in your models folder.</p>
                )}
                {list.models.map((model) => {
                  const live = list.managed && engine.state !== "stopped" && engine.model === model.name;
                  return (
                    <div className="row" key={model.file}>
                      <div className="info">
                        <strong>{model.name}</strong>
                        <span>
                          {gigabytes(model.size)}
                          {live && engine.state === "loading" && " · Loading…"}
                          {live && engine.state === "running" && " · Running"}
                        </span>
                      </div>
                      {live ? (
                        <button
                          type="button"
                          className="ghost-button"
                          disabled={busy}
                          onClick={() => void run(stopEngine)}
                        >
                          Stop
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="save"
                          disabled={busy}
                          onClick={() =>
                            void run(() => startEngine(pick.engine, model.file, pick.device))
                          }
                        >
                          Start
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            </>
          )}

          {section === "data" && (
            <div className="card">
              <h2>Data folder</h2>
              <div className="row">
                <div className="label">
                  <strong>Stored on this computer</strong>
                  <span>Your chats and settings live in this folder. Nothing is sent anywhere.</span>
                </div>
                <code className="control path">{view.data_dir}</code>
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
