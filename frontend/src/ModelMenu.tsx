// SPDX-License-Identifier: AGPL-3.0-or-later
import { stopEngine } from "./api";
import type { Engine, Everything } from "./api";
import { Icon } from "./icons";
import { useSettings } from "./settingsContext";
import { Menu, Switch } from "./ui";

const pretty = (name: string) => name.replace(/[-_.]?(UD-)?I?Q\d+(_\w+)*$/i, "").replace(/[-_]/g, " ");

/** What to call the model at the top of the chat, and what it is doing. */
export function describe(engine: Engine | null, all: Everything | null): { name: string; hint: string } {
  if (!engine || !all) return { name: "Marmalade", hint: "" };
  const chosen = all.models.find((m) => m.file === all.model_file);
  const outside = all.settings.engine_source === "external";
  if (outside) {
    const name = pretty(engine.model ?? all.settings.engine_model ?? "Your engine");
    return { name, hint: engine.state === "running" ? "" : all.engine_away ? "not connected" : "not running" };
  }
  const name = chosen ? chosen.name : engine.model;
  if (!name) return { name: all.models.length ? "Choose a model" : "No model yet", hint: "" };
  const hint = { running: "", loading: "loading", stopped: "", failed: "stopped by itself" }[engine.state];
  return { name: pretty(name), hint };
}

export function ModelMenu() {
  const { all, engine, change, refresh, open } = useSettings();
  const { name, hint } = describe(engine, all);
  const managed = all?.settings.engine_source !== "external";
  const canThink = managed
    ? all?.models.find((m) => m.file === all.model_file)?.thinking
    : all.engine_models.find((m) => m.id === all.engine_model)?.thinking;
  return (
    <Menu
      className="model-menu"
      label="Model"
      button={
        <>
          <span>{name}</span>
          {hint && <em>{hint}</em>}
          <Icon name="down" size={16} />
        </>
      }
    >
      {(close) => (
        <>
          {managed &&
            all?.models.map((model) => (
              <button
                key={model.file}
                type="button"
                className="menu-item"
                role="menuitemradio"
                aria-checked={model.file === all.model_file}
                onClick={() => {
                  close();
                  void change({ model_file: model.file });
                }}
              >
                <span>
                  {pretty(model.name)}
                  <small>
                    {!model.fits
                      ? "Doesn't fit in memory right now"
                      : model.tools === false
                        ? "Chat only, can't use the finance tools"
                        : model.thinking
                          ? "Can think first, and use the finance tools"
                          : "Can use the finance tools"}
                  </small>
                </span>
                {model.file === all.model_file && <Icon name="check" size={16} />}
              </button>
            ))}
          {!managed &&
            all.engine_models.map((model) => (
              <button
                key={model.id}
                type="button"
                className="menu-item"
                role="menuitemradio"
                aria-checked={model.id === all.engine_model}
                onClick={() => {
                  close();
                  void change({ engine_model: model.id });
                }}
              >
                <span>
                  {pretty(model.name)}
                  {model.tools === false && <small>Chat only, can't use the finance tools</small>}
                </span>
                {model.id === all.engine_model && <Icon name="check" size={16} />}
              </button>
            ))}
          {managed && all && !all.models.length && (
            <p className="menu-note">Put a GGUF model file in {all.models_dir} and it shows up here.</p>
          )}
          {all && (
            <label className="menu-item">
              <span>
                Think first
                <small>{canThink === false ? "This model can't" : "Slower, better on hard questions"}</small>
              </span>
              <Switch
                label="Think first"
                checked={all.settings.thinking && canThink !== false}
                disabled={canThink === false}
                onChange={(thinking) => void change({ thinking })}
              />
            </label>
          )}
          <hr />
          {engine?.managed && (
            <button
              type="button"
              className="menu-item"
              onClick={() => {
                close();
                void stopEngine().finally(refresh);
              }}
            >
              <span>
                Free up memory
                <small>Stops the model. It starts again with your next message</small>
              </span>
            </button>
          )}
          <button
            type="button"
            className="menu-item"
            onClick={() => {
              close();
              open("model");
            }}
          >
            <span>Model settings</span>
          </button>
        </>
      )}
    </Menu>
  );
}
