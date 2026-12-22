// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useRef, useState } from "react";

import { listEngines, startEngine } from "./api";
import type { EngineList, EngineStatus } from "./api";

interface Props {
  engine: EngineStatus;
  onChanged: () => void;
  onSettings: () => void;
}

const gigabytes = (bytes: number) => `${(bytes / 1024 ** 3).toFixed(1)} GB`;

export function ModelPicker({ engine, onChanged, onSettings }: Props) {
  const [open, setOpen] = useState(false);
  const [list, setList] = useState<EngineList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    listEngines()
      .then(setList)
      .catch(() =>
        setError("Couldn't load your models. Restart Marmalade (./start) to get the latest version."),
      );
    const onDown = (event: MouseEvent) => {
      if (!box.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  async function choose(file: string) {
    if (!list) return;
    setError(null);
    try {
      await startEngine(list.engine, file, list.device);
      setOpen(false);
      onChanged();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  }

  const label =
    engine.state === "running"
      ? (engine.model ?? "Model running")
      : engine.state === "loading"
        ? "Loading model…"
        : engine.state === "failed"
          ? "Engine stopped"
          : "Choose a model";

  return (
    <div className="picker" ref={box}>
      <button
        type="button"
        className={`model ${engine.state}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <i />
        <span>{label}</span>
        <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
          <path d="m2 3.5 3 3 3-3" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
        </svg>
      </button>
      {open && (
        <div className="popover" role="listbox">
          <p className="hint">Models on this computer</p>
          {list && list.models.length === 0 && (
            <p className="hint">No model files found in your models folder.</p>
          )}
          {list?.models.map((model) => {
            const active = engine.state !== "stopped" && engine.model === model.name;
            return (
              <button
                key={model.file}
                type="button"
                role="option"
                aria-selected={active}
                className={active ? "option active" : "option"}
                onClick={() => void choose(model.file)}
              >
                <span className="name">{model.name}</span>
                <span className="size">{gigabytes(model.size)}</span>
                {active && <span className="tick">✓</span>}
              </button>
            );
          })}
          {error && <p className="problem">{error}</p>}
          <button type="button" className="more" onClick={() => { setOpen(false); onSettings(); }}>
            Engine and model settings
          </button>
        </div>
      )}
    </div>
  );
}
