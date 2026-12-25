// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import { stopEngine } from "./api";
import { Icon } from "./icons";
import { canThink, describe, offered, pretty } from "./models";
import { useSettings } from "./settingsContext";
import { MANY, Menu, Switch, matching } from "./ui";

const LESS = "Not made for Finance, so less reliable there";

export function ModelMenu() {
  const { all, engine, change, refresh, open } = useSettings();
  const { name, hint } = describe(engine, all);
  const managed = all?.settings.engine_source !== "external";
  const thinks = all ? canThink(all) : undefined;
  const [search, setSearch] = useState("");
  const offers = managed || !all ? [] : offered(all.engine_offers);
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
                        ? LESS
                        : model.thinking
                          ? "Can think first"
                          : ""}
                  </small>
                </span>
                {model.file === all.model_file && <Icon name="check" size={16} />}
              </button>
            ))}
          {offers.length > MANY && (
            <input
              type="text"
              className="popup-search"
              value={search}
              placeholder="Search models"
              aria-label="Search models"
              spellCheck={false}
              onChange={(event) => setSearch(event.target.value)}
            />
          )}
          {offers.length > 0 && (
            <div className="offers">
              {matching(offers, ([, name]) => name, search).map(([id, name]) => (
                <button
                  key={id}
                  type="button"
                  className="menu-item"
                  role="menuitemradio"
                  aria-checked={id === all?.engine_model}
                  onClick={() => {
                    close();
                    setSearch("");
                    void change({ engine_model: id });
                  }}
                >
                  <span>
                    {name}
                    {all?.engine_offers.find((model) => model.id === id)?.tools === false && <small>{LESS}</small>}
                  </span>
                  {id === all?.engine_model && <Icon name="check" size={16} />}
                </button>
              ))}
            </div>
          )}
          {offers.length > MANY && <hr />}
          {managed && all && !all.models.length && (
            <p className="menu-note">Put a GGUF model file in {all.models_dir} and it shows up here.</p>
          )}
          {all && (
            <label className="menu-item">
              <span>
                Think first
                <small>{thinks === false ? "This model can't" : "Slower, better on hard questions"}</small>
              </span>
              <Switch
                label="Think first"
                checked={all.settings.thinking && thinks !== false}
                disabled={thinks === false}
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
