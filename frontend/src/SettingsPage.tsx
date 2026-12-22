// SPDX-License-Identifier: AGPL-3.0-or-later
// The layout, cards and rows follow Jan's settings screens (Apache-2.0, https://github.com/janhq/jan).
import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { getSettings, listEngines, saveSettings, startEngine, stopEngine } from "./api";
import type { EngineList, EngineStatus, Settings, SettingsView } from "./api";
import { MENU, isEngineSection } from "./settingsSections";
import type { Section } from "./settingsSections";

interface Props {
  section: Section;
  onSection: (section: Section) => void;
  engine: EngineStatus;
  onEngineChanged: () => void;
}

const gigabytes = (bytes: number) => `${(bytes / 1024 ** 3).toFixed(1)} GB`;

function Icon({ children }: { children: ReactNode }) {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
      <g fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round">
        {children}
      </g>
    </svg>
  );
}

const MENU_ICONS: Record<Section, ReactNode> = {
  general: <path d="M3 5.5h8M14 5.5h1M3 12.5h1M7 12.5h8M11 3.5v4M6 10.5v4" />,
  model: <path d="M9 2.5 14.5 5.5v7L9 15.5 3.5 12.5v-7zM3.5 5.5 9 8.5l5.5-3M9 8.5v7" />,
  "llama.cpp": (
    <>
      <rect x="4.5" y="4.5" width="9" height="9" rx="1.5" />
      <path d="M7 2.5v2M11 2.5v2M7 13.5v2M11 13.5v2M2.5 7h2M2.5 11h2M13.5 7h2M13.5 11h2" />
    </>
  ),
  strata: <path d="M9 3 15 6.5 9 10 3 6.5zM3 9.5 9 13l6-3.5M3 12.5 9 16l6-3.5" />,
};

function Card({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <div className="card">
      {title && <h2>{title}</h2>}
      {children}
    </div>
  );
}

interface ItemProps {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  column?: boolean;
}

function CardItem({ title, description, actions, column }: ItemProps) {
  return (
    <div className={column ? "item column" : "item"}>
      <div className="text">
        <h3>{title}</h3>
        {description && <span>{description}</span>}
      </div>
      {actions && <div className="actions">{actions}</div>}
    </div>
  );
}

export function SettingsPage({ section, onSection, engine, onEngineChanged }: Props) {
  const [view, setView] = useState<SettingsView | null>(null);
  const [draft, setDraft] = useState<Settings | null>(null);
  const [state, setState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [failed, setFailed] = useState(false);
  const [list, setList] = useState<EngineList | null>(null);
  const [listFailed, setListFailed] = useState(false);
  const [device, setDevice] = useState<"gpu" | "cpu" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getSettings()
      .then((loaded) => {
        setView(loaded);
        setDraft(loaded.settings);
      })
      .catch(() => setFailed(true));
  }, []);

  useEffect(() => {
    if (!isEngineSection(section)) return;
    listEngines()
      .then((loaded) => {
        setListFailed(false);
        setList(loaded);
        setDevice((current) => current ?? loaded.device);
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

  const header = isEngineSection(section)
    ? (MENU[1].items.find((item) => item.id === section)?.label ?? "Settings")
    : "Settings";

  const menu = (
    <nav className="settings-menu" aria-label="Settings">
      {MENU.map((group) => (
        <div className="group" key={group.heading ?? "main"}>
          {group.heading && <span className="heading">{group.heading}</span>}
          {group.items.map((item) => (
            <button
              key={item.id}
              type="button"
              className={item.id === section ? "active" : ""}
              onClick={() => onSection(item.id)}
            >
              <span className="icon">
                <Icon>{MENU_ICONS[item.id]}</Icon>
              </span>
              {item.label}
            </button>
          ))}
        </div>
      ))}
    </nav>
  );

  const frame = (content: ReactNode) => (
    <section className="chat settings">
      <header className="topbar">
        <h1>{header}</h1>
      </header>
      <div className="settings-body">
        {menu}
        <div className="scroller">
          <div className="page">{content}</div>
        </div>
      </div>
    </section>
  );

  if (failed) {
    return frame(
      <p className="error">
        Couldn't load settings. The app is probably still running an older version. Stop it with
        Ctrl+C, run ./start again, then reload this page.
      </p>,
    );
  }
  if (!view || !draft) return frame(null);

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

  const saveBar = (
    <div className="savebar">
      {state === "saved" && !changed && <span className="note">Saved</span>}
      {state === "error" && <span className="note bad">Could not save. Check the values.</span>}
      <button
        type="button"
        className="btn"
        disabled={!changed || state === "saving"}
        onClick={() => void save()}
      >
        Save
      </button>
    </div>
  );

  if (section === "general") {
    return frame(
      <Card title="Data folder">
        <CardItem
          title="Stored on this computer"
          description="Your chats and settings live in this folder. Nothing is sent anywhere."
          actions={<code className="path">{view.data_dir}</code>}
        />
      </Card>,
    );
  }

  if (section === "model") {
    return frame(
      <>
        <Card title="Generation">
          <CardItem
            title="Temperature"
            description="Lower is more focused and repeatable. Higher is more creative."
            actions={
              <div className="slider">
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
            }
          />
          <CardItem
            title="Thinking"
            description="Let reasoning models think before they answer. Much slower."
            actions={
              <label className="switch">
                <input
                  type="checkbox"
                  checked={draft.thinking}
                  onChange={(event) => update({ thinking: event.target.checked })}
                />
                <span />
              </label>
            }
          />
        </Card>
        <Card title="System prompt">
          <CardItem
            column
            title="Instructions"
            description="Sent at the start of every chat."
            actions={
              <>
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
              </>
            }
          />
        </Card>
        {saveBar}
      </>,
    );
  }

  // An engine page, laid out like Jan's model provider page.
  if (listFailed) {
    return frame(
      <p className="error">
        Couldn't load the engine list. The app is probably still running an older version. Stop it
        with Ctrl+C, run ./start again, then reload this page.
      </p>,
    );
  }
  const option = list?.engines.find((entry) => entry.id === section);
  if (!list || !option) return frame(null);

  const statusText =
    engine.state === "running"
      ? (engine.model ?? "Running")
      : engine.state === "loading"
        ? "Loading the model, this takes a few seconds."
        : engine.state === "failed"
          ? (engine.error ?? "The engine stopped.")
          : "No engine is running.";
  const chosenDevice = device ?? list.device;

  if (!option.ready) {
    return frame(
      <Card title={option.name}>
        <CardItem title="Not set up" description={option.note ?? "This engine cannot be started yet."} />
      </Card>,
    );
  }

  return frame(
    <>
      <Card>
        <CardItem
          title="Status"
          description={statusText}
          actions={
            <span className={`pill ${engine.state}`}>
              {{ running: "Running", loading: "Loading", stopped: "Stopped", failed: "Failed" }[engine.state]}
            </span>
          }
        />
        <CardItem
          title="Run on"
          description="The graphics card is much faster. The CPU works if a model is too big for it."
          actions={
            <select
              className="field"
              value={chosenDevice}
              onChange={(event) => setDevice(event.target.value as "gpu" | "cpu")}
            >
              <option value="gpu">Graphics card</option>
              <option value="cpu">CPU</option>
            </select>
          }
        />
        <CardItem
          title="Engine address"
          description="Where the engine listens. Change only if you know you need to."
          actions={
            <div className="inline">
              <input
                className="field wide"
                value={draft.engine_url}
                onChange={(event) => update({ engine_url: event.target.value })}
                spellCheck={false}
              />
              <button
                type="button"
                className="btn small"
                disabled={!changed || state === "saving"}
                onClick={() => void save()}
              >
                Save
              </button>
            </div>
          }
        />
      </Card>

      <Card title="Models">
        {problem && <p className="problem-line">{problem}</p>}
        {list.models.length === 0 && (
          <p className="aside">No model files found in your models folder.</p>
        )}
        {list.models.map((model) => {
          const live = list.managed && engine.state !== "stopped" && engine.model === model.name;
          return (
            <CardItem
              key={model.file}
              title={
                <span className="model-title">
                  {model.name}
                  <span className="badge">{gigabytes(model.size)}</span>
                  {live && engine.state === "loading" && <span className="badge on">Loading</span>}
                  {live && engine.state === "running" && <span className="badge on">Running</span>}
                </span>
              }
              actions={
                live ? (
                  <button
                    type="button"
                    className="btn secondary small"
                    disabled={busy}
                    onClick={() => void run(stopEngine)}
                  >
                    Stop
                  </button>
                ) : (
                  <button
                    type="button"
                    className="btn small"
                    disabled={busy}
                    onClick={() => void run(() => startEngine(section, model.file, chosenDevice))}
                  >
                    Start
                  </button>
                )
              }
            />
          );
        })}
      </Card>
    </>,
  );
}
