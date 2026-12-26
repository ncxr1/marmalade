// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import {
  disconnectBank,
  removeEngineKey,
  removeServiceKey,
  saveEngineKey,
  saveServiceKey,
  startEngine,
  stopEngine,
  openModelsFolder,
} from "./api";
import type { Connection, Everything, KeyedService, Settings } from "./api";
import { ago, gigabytes, tokens } from "./format";
import { Hardware } from "./Hardware";
import { Icon } from "./icons";
import type { IconName } from "./icons";
import { canThink, offered, place } from "./models";
import { useSettings } from "./settingsContext";
import type { Section } from "./settingsContext";
import { Choice, Confirm, Dialog, IconButton, Select, Switch } from "./ui";

const SECTIONS: readonly (readonly [Section, string, IconName])[] = [
  ["general", "General", "settings"],
  ["chat", "Chat", "chat"],
  ["model", "Model", "model"],
  ["hardware", "Hardware", "hardware"],
  ["sources", "Web and markets", "globe"],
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

function ChatPart({ all, change }: PartProps) {
  const { settings } = all;
  const able = canThink(all) !== false;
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
      <Row title="Think first" setting="thinking" text={able ? "The model works a question out before answering. Slower." : "The model you use now can't do this."}>
        <Switch
          label="Think first"
          checked={settings.thinking && able}
          disabled={!able}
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

function KeyRow({
  all,
  title = "Key",
  has = all.engine_key,
  about,
  save = saveEngineKey,
  remove = removeEngineKey,
}: {
  all: Everything;
  title?: string;
  has?: boolean;
  about?: ReactNode; // what the key is for, in place of the words for a model's key
  save?: (key: string) => Promise<unknown>;
  remove?: () => Promise<unknown>;
}) {
  const { refresh } = useSettings();
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const act = (job: Promise<unknown>) => {
    setBusy(true);
    void job
      .then(() => {
        setKey("");
        setProblem(null);
      })
      .catch((error: Error) => setProblem(error.message))
      .finally(() => {
        setBusy(false);
        void refresh();
      });
  };
  const kept = all.key_place === "keyring" ? "your system's keyring" : "a private file in the data folder";
  return (
    <Row
      title={title}
      stacked={!has}
      text={
        <>
          {about ??
            (has
              ? `Saved in ${kept}. It is only ever sent to this address.`
              : `Online services give you one. It is kept in ${kept} and only sent to this address.`)}
          {problem && <span className="problem">{problem}</span>}
        </>
      }
    >
      {has ? (
        <button type="button" className="button" disabled={busy} onClick={() => act(remove())}>
          Remove key
        </button>
      ) : (
        <form
          className="key-form"
          onSubmit={(event) => {
            event.preventDefault();
            act(save(key));
          }}
        >
          <input
            type="password"
            value={key}
            autoComplete="off"
            spellCheck={false}
            placeholder="Paste your key"
            aria-label={title === "Key" ? title : `${title} key`}
            onChange={(event) => setKey(event.target.value)}
          />
          <button type="submit" className="button primary" disabled={busy || !key.trim()}>
            {busy ? "Checking…" : "Save"}
          </button>
        </form>
      )}
    </Row>
  );
}

function Elsewhere({ all, change }: PartProps) {
  const { settings, engine_offers: offers, engine_places: places } = all;
  const engine = useSettings().engine ?? all.engine;
  const running = engine.state === "running";
  return (
    <>
      <Row
        title="Address"
        setting="engine_url"
        stacked
        text={
          <>
            Any service or engine with an OpenAI-style address works.
            {places.length > 0 && " Switch to "}
            {places.map((url, n) => (
              <span key={url}>
                {n > 0 && (n === places.length - 1 ? " or " : ", ")}
                <button type="button" className="text-button" onClick={() => change({ engine_url: url })}>
                  {place(url)}
                </button>
              </span>
            ))}
            {places.length > 0 && "."}
          </>
        }
      >
        <TextSetting
          key={settings.engine_url}
          label="Address"
          value={settings.engine_url}
          onSave={(engine_url) => change({ engine_url })}
        />
      </Row>
      <KeyRow key={`key ${settings.engine_url}`} all={all} />
      <Row
        title="Model"
        stacked={running && !offers.length}
        text={
          !running
            ? (engine.error ?? "Not connected.")
            : !offers.length
              ? "It doesn't list its models. Type the name of the one to use."
              : engine.model
                ? `Connected${engine.context ? `, with room for a ${tokens(engine.context)} conversation` : ""}.`
                : "Connected. Choose which model to use."
        }
      >
        {offers.length > 0 && (
          <Select
            label="Model"
            value={all.engine_model}
            options={offered(offers)}
            onChange={(engine_model) => change({ engine_model })}
          />
        )}
        {running && !offers.length && (
          <TextSetting
            key={settings.engine_model ?? ""}
            label="Model"
            value={settings.engine_model ?? ""}
            onSave={(engine_model) => change({ engine_model: engine_model.trim() || null })}
          />
        )}
      </Row>
      {running && all.engine.context === null && (
        <Row
          title="Conversation length"
          text="How much of a chat the model can keep in mind. This one doesn't say, so set it if you know it."
        >
          <Select
            label="Conversation length"
            value={settings.context}
            options={[[0, "Automatic"], ...[...LENGTHS, 262144, 1048576].map((n) => [n, tokens(n)] as const)]}
            onChange={(context) => change({ context })}
          />
        </Row>
      )}
    </>
  );
}

function ModelPart({ all, change }: PartProps) {
  const { settings, models, plan, memory } = all;
  const [problem, setProblem] = useState<string | null>(null);
  const own = settings.engine_source === "managed";
  const limit = models.find((m) => m.file === all.model_file)?.context ?? Infinity;
  const lengths = [...new Set([...LENGTHS.filter((n) => n <= limit), ...(settings.context ? [settings.context] : [])])].sort(
    (a, b) => a - b,
  );
  return (
    <>
      <Row
        title="Where the model runs"
        setting="engine_source"
        text={
          own
            ? "On this computer. Marmalade starts and stops it for you."
            : "With an online service, or an engine you started yourself."
        }
      >
        <Choice
          label="Where the model runs"
          value={settings.engine_source}
          options={[["managed", "In Marmalade"], ["external", "Somewhere else"]]}
          onChange={(engine_source) => change({ engine_source })}
        />
      </Row>
      {!own && <Elsewhere all={all} change={change} />}
      {own && (
        <>
          <Row
            title="Model"
            setting="model_file"
            text={
              <>
                {models.length
                  ? (plan?.summary ?? "Choose one of your models.")
                  : "None on this computer yet. Add a model file (.gguf), or choose Somewhere else above to use an online service."}
                {problem && <span className="problem">{problem}</span>}
              </>
            }
          >
            {!models.length && (
              <button
                type="button"
                className="button"
                onClick={() =>
                  void openModelsFolder()
                    .then(() => setProblem(null))
                    .catch((error: Error) => setProblem(error.message))
                }
              >
                Open folder
              </button>
            )}
            {models.length > 0 && (
              <Select
                label="Model"
                value={all.model_file}
                options={models.map((model) => [model.file, model.fits ? model.name : `${model.name} (doesn't fit)`])}
                onChange={(model_file) => change({ model_file })}
              />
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
            <Select
              label="Conversation length"
              value={settings.context}
              options={[
                [0, `Automatic${plan?.fits && !settings.context ? ` (${tokens(plan.context)})` : ""}`],
                ...lengths.map((n) => [n, tokens(n)] as const),
              ]}
              onChange={(context) => change({ context })}
            />
          </Row>
          <Row title="Start with Marmalade" text="Loads the model as soon as the app opens, so the first answer is faster.">
            <Switch
              label="Start with Marmalade"
              checked={settings.start_on_open}
              onChange={(start_on_open) => change({ start_on_open })}
            />
          </Row>
          <Row title="Stop when not used" text="Gives the memory back. The next message starts the model again.">
            <Select
              label="Stop when not used"
              value={settings.stop_when_idle}
              options={[...new Set([...IDLE, settings.stop_when_idle])].map((n) => [n, n ? `After ${n} minutes` : "Never"])}
              onChange={(stop_when_idle) => change({ stop_when_idle })}
            />
          </Row>
        </>
      )}
    </>
  );
}

const SERVICES: readonly { id: KeyedService; name: string; about: string; page: string }[] = [
  {
    id: "tinyfish",
    name: "TinyFish",
    about: "Searches the web and reads pages. The free plan covers 500 searches an hour.",
    page: "https://agent.tinyfish.ai/sign-up",
  },
  {
    id: "exa",
    name: "Exa",
    about: "Searches the web and reads pages. Works without a key too, up to a daily limit.",
    page: "https://dashboard.exa.ai/api-keys",
  },
  {
    id: "tavily",
    name: "Tavily",
    about: "Searches the web and reads pages. The free plan covers 1,000 searches a month.",
    page: "https://app.tavily.com/home",
  },
  {
    id: "firecrawl",
    name: "Firecrawl",
    about:
      "Company filings, earnings calls, insider trades, interest rates and inflation, in Finance mode. Each lookup uses some of your monthly credits.",
    page: "https://www.firecrawl.dev/app/api-keys",
  },
];

function Sources({ all, change }: PartProps) {
  const { settings, searches, keys } = all;
  const names = searches.map((s) => (s.id === "own" ? `${s.name} (your model's own)` : s.name));
  const chosen = settings.search_service === "auto" || searches.some((s) => s.id === settings.search_service);
  return (
    <>
      <Row
        title="Search the web"
        text="Lets any chat look things up. A search service gets the search words and the pages to open, and nothing about your accounts."
      >
        <Switch label="Search the web" checked={settings.web_search} onChange={(web_search) => change({ web_search })} />
      </Row>
      {settings.web_search && (
        <Row
          title="Search with"
          text={`Automatic starts with ${names[0]}${names.length > 1 ? `, and goes on to ${names.slice(1).join(", then ")} if that can't answer` : ""}.`}
        >
          <Select
            label="Search with"
            value={chosen ? settings.search_service : "auto"}
            options={[["auto", "Automatic"] as const, ...searches.map((s) => [s.id, s.name] as const)]}
            onChange={(search_service) => change({ search_service })}
          />
        </Row>
      )}
      <Row
        title="Live market data"
        setting="market_data"
        text="Prices and company figures from Yahoo Finance. TradingView and CoinGecko fill in when it has no answer, and Forex Factory has the week's economic events. They are sent only ticker symbols, never your amounts."
      >
        <Switch label="Live market data" checked={settings.market_data} onChange={(market_data) => change({ market_data })} />
      </Row>
      {SERVICES.map((service) => (
        <KeyRow
          key={service.id}
          all={all}
          title={service.name}
          has={keys[service.id]}
          about={
            <>
              {service.about}{" "}
              {!keys[service.id] && (
                <a href={service.page} target="_blank" rel="noreferrer">
                  Get a key
                </a>
              )}
            </>
          }
          save={(key) => saveServiceKey(service.id, key)}
          remove={() => removeServiceKey(service.id)}
        />
      ))}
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
        title="Run calculations as code"
        setting="code_tool"
        text="Lets the assistant write small programs for things like loan schedules. They run sealed off, without files or internet."
      >
        <Switch label="Run calculations as code" checked={settings.code_tool} onChange={(code_tool) => change({ code_tool })} />
      </Row>
      <Row title="Lookups per answer" text="How many times it may go back for more before it has to answer.">
        <Select
          label="Lookups per answer"
          value={settings.tool_rounds}
          options={[...new Set([4, 8, 12, 20, settings.tool_rounds])].sort((a, b) => a - b).map((n) => [n, `Up to ${n}`])}
          onChange={(tool_rounds) => change({ tool_rounds })}
        />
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
            {all.abilities.auto_sync
              ? "A daily request to SimpleFIN for your accounts. "
              : "Nothing about your accounts, except when you press Sync. "}
            {all.settings.market_data &&
              "Ticker symbols go to Yahoo Finance, and to TradingView or CoinGecko when it has no answer. Time Regulator is asked about market hours. "}
            {all.settings.web_search && "When the assistant searches the web, the search words go to the search service. "}
            {all.abilities.library && "What it looks up in Firecrawl's finance library goes to Firecrawl. "}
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
        {all && section === "hardware" && <Hardware all={all} />}
        {parts && section === "sources" && <Sources {...parts} />}
        {parts && section === "finance" && (
          <Finance {...parts} connection={connection} onMoney={onMoney} onMoneyChanged={onMoneyChanged} />
        )}
        {all && section === "data" && <Data all={all} />}
      </div>
    </Dialog>
  );
}
