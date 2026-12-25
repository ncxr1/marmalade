// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { disconnectBank, removeEngineKey, saveEngineKey, startEngine, stopEngine } from "./api";
import type { Connection, Everything, Settings } from "./api";
import { ago, gigabytes, tokens } from "./format";
import { Icon } from "./icons";
import type { IconName } from "./icons";
import { useSettings } from "./settingsContext";
import type { Section } from "./settingsContext";
import { Choice, Confirm, Dialog, IconButton, Switch } from "./ui";

const SECTIONS: readonly (readonly [Section, string, IconName])[] = [
  ["general", "General", "settings"],
  ["chat", "Chat", "chat"],
  ["model", "Model", "model"],
  ["finance", "Finance", "portfolio"],
  ["data", "Your data", "data"],
];

function Row({
  title,
  text,
  setting,
  stacked,
  children,
}: {
  title: string;
  text?: ReactNode;
  setting?: keyof Settings; // whose notes to show under it
  stacked?: boolean;
  children?: ReactNode;
}) {
  const { all, change } = useSettings();
  const notes = all?.notes.filter((note) => note.setting === setting) ?? [];
  return (
    <div className={`setting ${stacked ? "stacked" : ""}`}>
      <div className="setting-text">
        <h3>{title}</h3>
        {text && <p>{text}</p>}
        {notes.map((note) => (
          <p key={note.text} className={`setting-note ${note.kind}`}>
            {note.kind === "warning" && <Icon name="warning" size={14} />}
            <span>
              {note.text}{" "}
              {note.fix && (
                <button type="button" className="text-button" onClick={() => void change(note.fix!)}>
                  {note.fix_label}
                </button>
              )}
            </span>
          </p>
        ))}
      </div>
      {children && <div className="setting-control">{children}</div>}
    </div>
  );
}

/** A text box that saves when the user is done with it, not on every key. */
function TextSetting({
  value,
  label,
  long,
  placeholder,
  onSave,
}: {
  value: string;
  label: string;
  long?: boolean;
  placeholder?: string;
  onSave: (value: string) => void;
}) {
  const [draft, setDraft] = useState(value);
  const save = () => {
    if (draft !== value) onSave(draft);
  };
  const shared = { value: draft, "aria-label": label, placeholder, onBlur: save };
  return long ? (
    <textarea {...shared} rows={4} maxLength={4000} onChange={(event) => setDraft(event.target.value)} />
  ) : (
    <input
      {...shared}
      type="text"
      spellCheck={false}
      onChange={(event) => setDraft(event.target.value)}
      onKeyDown={(event) => event.key === "Enter" && save()}
    />
  );
}

type PartProps = { all: Everything; change: (patch: Partial<Settings>) => void };

function General({ all: { settings }, change }: PartProps) {
  return (
    <>
      <Row title="Theme">
        <Choice
          label="Theme"
          value={settings.theme}
          options={[["system", "System"], ["light", "Light"], ["dark", "Dark"]]}
          onChange={(theme) => change({ theme })}
        />
      </Row>
      <Row title="Hide amounts" text="Shows dots instead of money on the Money and Portfolio pages.">
        <Switch label="Hide amounts" checked={settings.hide_amounts} onChange={(hide_amounts) => change({ hide_amounts })} />
      </Row>
      <Row
        title="New chats start in"
        setting="default_mode"
        text="Finance can look things up in your accounts. You can switch it in any chat."
      >
        <Choice
          label="New chats start in"
          value={settings.default_mode}
          options={[["chat", "Chat"], ["finance", "Finance"]]}
          onChange={(default_mode) => change({ default_mode })}
        />
      </Row>
    </>
  );
}

function ChatPart({ all: { settings, models, model_file }, change }: PartProps) {
  const canThink = models.find((m) => m.file === model_file)?.thinking !== false;
  return (
    <>
      <Row title="Answer length">
        <Choice
          label="Answer length"
          value={settings.reply_length}
          options={[["short", "Short"], ["normal", "Normal"], ["detailed", "Detailed"]]}
          onChange={(reply_length) => change({ reply_length })}
        />
      </Row>
      <Row title="Style" text="Precise gives steadier answers and is better with numbers.">
        <Choice
          label="Style"
          value={settings.temperature <= 0.4 ? "precise" : settings.temperature <= 0.8 ? "balanced" : "creative"}
          options={[["precise", "Precise"], ["balanced", "Balanced"], ["creative", "Creative"]]}
          onChange={(style) => change({ temperature: { precise: 0.3, balanced: 0.7, creative: 1 }[style] })}
        />
      </Row>
      <Row title="Think first" setting="thinking" text="The model works a question out before answering. Slower.">
        <Switch
          label="Think first"
          checked={settings.thinking && canThink}
          disabled={!canThink}
          onChange={(thinking) => change({ thinking })}
        />
      </Row>
      <Row title="Your instructions" text="What Marmalade should know about you or do in every chat." stacked>
        <TextSetting
          long
          label="Your instructions"
          value={settings.instructions}
          placeholder="For example: I'm paid every two weeks. Round to whole dollars."
          onSave={(instructions) => change({ instructions })}
        />
      </Row>
    </>
  );
}

const LENGTHS = [4096, 8192, 16384, 32768, 65536, 131072];
const IDLE = [0, 5, 15, 30, 60];

function EngineRow({ all }: { all: Everything }) {
  const { engine, refresh } = useSettings();
  const [problem, setProblem] = useState<string | null>(null);
  if (!engine) return null;
  const act = (job: Promise<unknown>) =>
    void job
      .then(() => setProblem(null))
      .catch((error: Error) => setProblem(error.message))
      .finally(refresh);
  const state =
    engine.state === "running"
      ? `Running${engine.context ? ` with a ${tokens(engine.context)} conversation` : ""}.`
      : engine.state === "loading"
        ? "Loading the model…"
        : engine.state === "failed"
          ? (engine.error ?? "It stopped by itself.")
          : all.model_file
            ? "Not running. It starts with your next message."
            : "Not running.";
  return (
    <Row
      title="Status"
      text={
        <>
          {state}
          {engine.restart && <> {engine.restart} The change takes effect with your next message.</>}
          {problem && <span className="problem">{problem}</span>}
        </>
      }
    >
      {engine.managed ? (
        <>
          {engine.restart && (
            <button type="button" className="button" onClick={() => act(startEngine())}>
              Restart now
            </button>
          )}
          <button type="button" className="button" onClick={() => act(stopEngine())}>
            Stop
          </button>
        </>
      ) : (
        <button type="button" className="button" disabled={!all.model_file} onClick={() => act(startEngine())}>
          Start now
        </button>
      )}
    </Row>
  );
}

const STRATA = "http://127.0.0.1:8089/v1";
const DIGBY = { engine_url: "https://api.cql.ca/v1", engine_model: "Digby-Dart-1" };
const DIGBY_KEYS = "https://app.cql.ca/account/keys";

function KeyRow({ all }: { all: Everything }) {
  const { refresh } = useSettings();
  const [key, setKey] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const act = (job: Promise<unknown>) =>
    void job
      .then(() => {
        setKey("");
        setProblem(null);
      })
      .catch((error: Error) => setProblem(error.message))
      .finally(refresh);
  const place = all.key_place === "keyring" ? "your system's keyring" : "a private file in the data folder";
  return (
    <Row
      title="Key"
      stacked={!all.engine_key}
      text={
        <>
          {all.engine_key ? (
            `Saved in ${place}. It is only ever sent to this address.`
          ) : all.settings.engine_url === DIGBY.engine_url ? (
            <>
              <a href={DIGBY_KEYS} target="_blank" rel="noreferrer">
                Get a key from CQL
              </a>{" "}
              and paste it here. It is kept in {place}.
            </>
          ) : (
            `Only if it asks for one. It is kept in ${place}.`
          )}
          {problem && <span className="problem">{problem}</span>}
        </>
      }
    >
      {all.engine_key ? (
        <button type="button" className="button" onClick={() => act(removeEngineKey())}>
          Remove
        </button>
      ) : (
        <form
          className="key-form"
          onSubmit={(event) => {
            event.preventDefault();
            act(saveEngineKey(key));
          }}
        >
          <input
            type="password"
            value={key}
            autoComplete="off"
            spellCheck={false}
            placeholder="Paste your key"
            aria-label="Key"
            onChange={(event) => setKey(event.target.value)}
          />
          <button type="submit" className="button primary" disabled={!key.trim()}>
            Save
          </button>
        </form>
      )}
    </Row>
  );
}

function OwnEngine({ all, change }: PartProps) {
  const { settings, engine_models: offers } = all;
  const engine = useSettings().engine ?? all.engine;
  return (
    <>
      <Row
        title="Its address"
        setting="engine_url"
        stacked
        text={
          <>
            Any engine with an OpenAI-style address works.{" "}
            <button type="button" className="text-button" onClick={() => change(DIGBY)}>
              Use Digby from CQL
            </button>
            {all.strata && (
              <>
                {" or "}
                <button type="button" className="text-button" onClick={() => change({ engine_url: STRATA })}>
                  Strata on this computer
                </button>
              </>
            )}
          </>
        }
      >
        <TextSetting
          key={settings.engine_url}
          label="Engine address"
          value={settings.engine_url}
          onSave={(engine_url) => change({ engine_url })}
        />
      </Row>
      <KeyRow key={settings.engine_url} all={all} />
      <Row
        title="Model"
        text={
          engine.state === "running"
            ? `Connected${engine.context ? `, with room for a ${tokens(engine.context)} conversation` : ""}.`
            : (engine.error ?? "Not connected.")
        }
      >
        {offers.length > 1 && (
          <select
            aria-label="Model"
            value={all.engine_model ?? ""}
            onChange={(event) => change({ engine_model: event.target.value })}
          >
            {offers.map((offer) => (
              <option key={offer.id} value={offer.id}>
                {offer.name}
              </option>
            ))}
          </select>
        )}
      </Row>
    </>
  );
}

function ModelPart({ all, change }: PartProps) {
  const { settings, models, plan, memory } = all;
  const own = settings.engine_source === "managed";
  const limit = models.find((m) => m.file === all.model_file)?.context ?? Infinity;
  const lengths = [...new Set([...LENGTHS.filter((n) => n <= limit), ...(settings.context ? [settings.context] : [])])].sort(
    (a, b) => a - b,
  );
  return (
    <>
      <Row
        title="Run models with"
        setting="engine_source"
        text={own ? "Marmalade starts and stops llama.cpp for you." : "One you started yourself, or an online service."}
      >
        <Choice
          label="Run models with"
          value={settings.engine_source}
          options={[["managed", "Marmalade"], ["external", "Another engine"]]}
          onChange={(engine_source) => change({ engine_source })}
        />
      </Row>
      {!own && <OwnEngine all={all} change={change} />}
      {own && (
        <>
          <Row
            title="Model"
            setting="model_file"
            text={
              models.length ? (
                (plan?.summary ?? "Choose one of your models.")
              ) : (
                <>
                  Put a GGUF model file in <code>{all.models_dir}</code> and it shows up here.
                </>
              )
            }
          >
            {models.length > 0 && (
              <select
                aria-label="Model"
                value={all.model_file ?? ""}
                onChange={(event) => change({ model_file: event.target.value })}
              >
                {!all.model_file && <option value="">Choose…</option>}
                {models.map((model) => (
                  <option key={model.file} value={model.file}>
                    {model.name}
                    {model.fits ? "" : " (doesn't fit)"}
                  </option>
                ))}
              </select>
            )}
          </Row>
          <EngineRow all={all} />
          <Row
            title="Run on"
            setting="device"
            text={
              memory.gpu_total
                ? `Automatic uses the graphics card when the model fits. It has ${gigabytes(memory.gpu_free ?? 0)} of ${gigabytes(memory.gpu_total)} free.`
                : "No supported graphics card was found, so models run on the CPU."
            }
          >
            <Choice
              label="Run on"
              value={settings.device}
              options={[["auto", "Automatic"], ["gpu", "Graphics card"], ["cpu", "CPU"]]}
              onChange={(device) => change({ device })}
            />
          </Row>
          <Row
            title="Conversation length"
            setting="context"
            text="How much of a chat the model can keep in mind. Automatic picks the longest that fits in memory."
          >
            <select
              aria-label="Conversation length"
              value={settings.context}
              onChange={(event) => change({ context: Number(event.target.value) })}
            >
              <option value={0}>Automatic{plan?.fits && !settings.context ? ` (${tokens(plan.context)})` : ""}</option>
              {lengths.map((n) => (
                <option key={n} value={n}>
                  {tokens(n)}
                </option>
              ))}
            </select>
          </Row>
          <Row title="Start with Marmalade" text="Loads the model as soon as the app opens, so the first answer is faster.">
            <Switch
              label="Start with Marmalade"
              checked={settings.start_on_open}
              onChange={(start_on_open) => change({ start_on_open })}
            />
          </Row>
          <Row title="Stop when not used" text="Gives the memory back. The next message starts the model again.">
            <select
              aria-label="Stop when not used"
              value={settings.stop_when_idle}
              onChange={(event) => change({ stop_when_idle: Number(event.target.value) })}
            >
              {[...new Set([...IDLE, settings.stop_when_idle])].map((n) => (
                <option key={n} value={n}>
                  {n ? `After ${n} minutes` : "Never"}
                </option>
              ))}
            </select>
          </Row>
        </>
      )}
    </>
  );
}

function Finance({
  all: { settings },
  change,
  connection,
  onMoney,
  onMoneyChanged,
}: PartProps & { connection: Connection | null; onMoney: () => void; onMoneyChanged: () => void }) {
  const [asking, setAsking] = useState(false);
  const bank = connection?.kind === "simplefin";
  return (
    <>
      <Row
        title="Bank connection"
        text={
          bank
            ? `Connected through SimpleFIN, which can only read. ${connection.last_sync ? `Synced ${ago(connection.last_sync)}.` : "Not synced yet."}`
            : connection
              ? "You're looking at sample data. Connecting a bank replaces it."
              : "Connect your bank through SimpleFIN on the Money page."
        }
      >
        {connection ? (
          <button type="button" className="button" onClick={() => setAsking(true)}>
            {bank ? "Disconnect" : "Remove sample data"}
          </button>
        ) : (
          <button type="button" className="button" onClick={onMoney}>
            Connect
          </button>
        )}
      </Row>
      <Row title="Sync every day" setting="auto_sync" text="Brings in new transactions once a day while Marmalade is open.">
        <Switch label="Sync every day" checked={settings.auto_sync} onChange={(auto_sync) => change({ auto_sync })} />
      </Row>
      <Row
        title="Live market data"
        setting="market_data"
        text="Prices, price history and company figures from Yahoo Finance. Only the ticker symbols are sent, never your amounts."
      >
        <Switch label="Live market data" checked={settings.market_data} onChange={(market_data) => change({ market_data })} />
      </Row>
      <Row
        title="Run calculations as code"
        setting="code_tool"
        text="Lets the assistant write small programs for things like loan schedules. They run sealed off, without files or internet."
      >
        <Switch label="Run calculations as code" checked={settings.code_tool} onChange={(code_tool) => change({ code_tool })} />
      </Row>
      <Row title="Lookups per answer" text="How many times it may go back for more before it has to answer.">
        <select
          aria-label="Lookups per answer"
          value={settings.tool_rounds}
          onChange={(event) => change({ tool_rounds: Number(event.target.value) })}
        >
          {[...new Set([4, 8, 12, 20, settings.tool_rounds])]
            .sort((a, b) => a - b)
            .map((n) => (
              <option key={n} value={n}>
                Up to {n}
              </option>
            ))}
        </select>
      </Row>
      {asking && (
        <Confirm
          title={bank ? "Disconnect your bank?" : "Remove the sample data?"}
          text={
            bank
              ? "This deletes the accounts and transactions it brought from this computer. To connect again you need a new SimpleFIN token."
              : "The sample accounts, transactions and budgets go away."
          }
          action={bank ? "Disconnect" : "Remove"}
          onConfirm={() => void disconnectBank().finally(onMoneyChanged)}
          onClose={() => setAsking(false)}
        />
      )}
    </>
  );
}

function Data({ all }: { all: Everything }) {
  return (
    <>
      <Row
        title="Where it is"
        text={
          <>
            Chats, accounts and settings are in <code>{all.data_dir}</code> on this computer.
          </>
        }
      />
      <Row
        title="Encryption"
        text={
          all.key_place === "keyring"
            ? "Your chats and accounts are encrypted. The key is in your system's keyring, so there is no password to type."
            : "Your chats and accounts are encrypted, but the key is in a file next to them because Marmalade was told not to use the system's keyring."
        }
      />
      <Row
        title="What goes over the internet"
        text={
          <>
            {all.abilities.auto_sync || all.settings.market_data
              ? [
                  all.abilities.auto_sync && "a daily request to SimpleFIN for your accounts",
                  all.settings.market_data && "ticker symbols to Yahoo Finance",
                ]
                  .filter(Boolean)
                  .join(", and ")
                  .replace(/^a/, "A") + "."
              : "Nothing about your accounts, except when you press Sync."}{" "}
            {all.engine_away
              ? `Your chats go to ${all.engine_away}, which runs the model.`
              : "Your chats never leave this computer."}
          </>
        }
      />
    </>
  );
}

export function SettingsDialog({
  section,
  onSection,
  onClose,
  connection,
  onMoney,
  onMoneyChanged,
}: {
  section: Section;
  onSection: (section: Section) => void;
  onClose: () => void;
  connection: Connection | null;
  onMoney: () => void;
  onMoneyChanged: () => void;
}) {
  const { all, error, change, refresh } = useSettings();
  useEffect(() => void refresh(), [refresh]);
  const parts = all && { all, change: (patch: Partial<Settings>) => void change(patch) };
  return (
    <Dialog title="Settings" className="settings" onClose={onClose}>
      <nav>
        <IconButton icon="close" label="Close settings" onClick={onClose} />
        {SECTIONS.map(([id, name, icon]) => (
          <button
            key={id}
            type="button"
            className={`row ${id === section ? "active" : ""}`}
            aria-current={id === section ? "page" : undefined}
            onClick={() => onSection(id)}
          >
            <Icon name={icon} />
            <span>{name}</span>
          </button>
        ))}
      </nav>
      <div className="settings-body">
        <h2>{SECTIONS.find(([id]) => id === section)?.[1]}</h2>
        {error && <p className="problem">{error}</p>}
        {parts && section === "general" && <General {...parts} />}
        {parts && section === "chat" && <ChatPart {...parts} />}
        {parts && section === "model" && <ModelPart {...parts} />}
        {parts && section === "finance" && (
          <Finance {...parts} connection={connection} onMoney={onMoney} onMoneyChanged={onMoneyChanged} />
        )}
        {all && section === "data" && <Data all={all} />}
      </div>
    </Dialog>
  );
}
