// SPDX-License-Identifier: AGPL-3.0-or-later
import { parseSSE } from "./sse";

export type Mode = "chat" | "finance";
export type Place = "" | "money" | "portfolio";
export type Unit = "money" | "percent" | "number" | "text" | "big";
export type Cell = string | number | null;

export interface TableView {
  type: "table";
  title: string;
  columns: string[];
  rows: Cell[][];
  units: Unit[];
  sql?: string;
}

export interface ChartView {
  type: "chart";
  chart: "bar" | "line" | "stacked";
  title: string;
  labels: string[];
  series: { name: string; values: number[] }[];
  unit: Unit;
  sql?: string;
}

export type StepView =
  | TableView
  | ChartView
  | { type: "calc"; text: string }
  | { type: "code"; code: string; output: string }
  | { type: "links"; items: { title: string; url: string; date: string }[]; by: string };

export interface Step {
  id: string;
  name: string;
  label: string;
  args?: Record<string, unknown>;
  ok?: boolean; // missing while it runs
  repeat?: boolean;
  result?: string;
  view?: StepView | null;
}

export interface Figures {
  checked: number;
  missing: string[];
  links?: string[]; // ones it wasn't given. Older answers weren't checked for them
}

export interface Conversation {
  id: string;
  title: string;
  mode: Mode;
  place: Place;
  project_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface Project {
  id: string;
  name: string;
  instructions: string;
  created_at: string;
}

export interface Message {
  id: number;
  role: "user" | "assistant";
  content: string;
  reasoning: string;
  steps: Step[];
  figures: Figures | null;
  created_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
}

/** What the server said went wrong, in words meant for the user. */
async function problem(response: Response): Promise<Error> {
  try {
    const detail = ((await response.json()) as { detail?: unknown }).detail;
    if (typeof detail === "string") return new Error(detail);
  } catch {
    // not JSON
  }
  return new Error(`Marmalade had a problem (error ${response.status}).`);
}

const OFFLINE = "Marmalade isn't answering. Is it still running?";

async function call(url: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(url, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new Error(OFFLINE, { cause: error });
  }
  if (!response.ok) throw await problem(response);
  return response;
}

async function request<T>(url: string, method = "GET", body?: unknown): Promise<T> {
  const response = await call(url, {
    method,
    ...(body === undefined
      ? {}
      : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  });
  return (response.status === 204 ? undefined : await response.json()) as T;
}

const query = (values: Record<string, string | number | undefined>) => {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries(values)) {
    if (value !== undefined && value !== "") params.set(name, String(value));
  }
  const text = params.toString();
  return text ? `?${text}` : "";
};

export const listConversations = (search = "") =>
  request<Conversation[]>(`/api/conversations${query({ search })}`);
export const createConversation = (mode: Mode, place: Place, project_id: string | null = null) =>
  request<Conversation>("/api/conversations", "POST", { mode, place, project_id });
export const getConversation = (id: string) =>
  request<ConversationDetail>(`/api/conversations/${id}`);
/** An empty project_id takes the chat out of its project. */
export const changeConversation = (id: string, change: { title?: string; mode?: Mode; project_id?: string }) =>
  request<Conversation>(`/api/conversations/${id}`, "PATCH", change);
export const deleteConversation = (id: string) =>
  request<void>(`/api/conversations/${id}`, "DELETE");

export const listProjects = () => request<Project[]>("/api/projects");
export const createProject = (name: string) => request<Project>("/api/projects", "POST", { name });
export const changeProject = (id: string, change: { name?: string; instructions?: string }) =>
  request<Project>(`/api/projects/${id}`, "PATCH", change);
export const deleteProject = (id: string) => request<void>(`/api/projects/${id}`, "DELETE");

export interface ProjectFile {
  id: number;
  name: string;
  size: number; // bytes
  added_at: string;
}
export const listFiles = (project: string) => request<ProjectFile[]>(`/api/projects/${project}/files`);
export async function addFile(project: string, file: File): Promise<ProjectFile> {
  const response = await call(`/api/projects/${project}/files`, {
    method: "POST",
    headers: { "X-File-Name": encodeURIComponent(file.name) },
    body: file,
  });
  return (await response.json()) as ProjectFile;
}
export const removeFile = (project: string, id: number) =>
  request<void>(`/api/projects/${project}/files/${id}`, "DELETE");

export type ReplyEvent =
  | { event: "status"; data: { text: string } }
  | { event: "delta"; data: { content: string; reasoning: string } }
  | { event: "aside"; data: { content: string } }
  | { event: "retract"; data: object }
  | { event: "step"; data: Step }
  | { event: "trimmed"; data: object }
  | { event: "cut_off"; data: object }
  | { event: "figures"; data: Figures }
  | { event: "done"; data: { message_id: number | null } }
  | { event: "error"; data: { message: string } };

/** Send a message, or ask again with no body, and hand over each piece of the reply. */
export async function streamReply(
  id: string,
  body: { content: string; replaces?: number } | null,
  signal: AbortSignal,
  onEvent: (event: ReplyEvent) => void,
): Promise<void> {
  const response = await call(`/api/conversations/${id}/${body ? "messages" : "retry"}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
    signal,
  });
  if (!response.body) throw new Error(OFFLINE);
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    const parsed = parseSSE(buffer + decoder.decode(value, { stream: true }));
    buffer = parsed.rest;
    for (const event of parsed.events) onEvent(event as ReplyEvent);
  }
}

// --- Settings and the engine ---

export interface Settings {
  theme: "system" | "light" | "dark";
  hide_amounts: boolean;
  default_mode: Mode;
  reply_length: "short" | "normal" | "detailed";
  instructions: string;
  temperature: number;
  thinking: boolean;
  engine_source: "managed" | "external";
  engine_url: string;
  engine_model: string | null;
  engine_models: Record<string, string>; // by address, as last used
  model_file: string | null;
  device: "auto" | "gpu" | "cpu";
  context: number;
  start_on_open: boolean;
  stop_when_idle: number;
  web_search: boolean;
  search_service: SearchService;
  market_data: boolean;
  auto_sync: boolean;
  code_tool: boolean;
  tool_rounds: number;
}

export type SearchService = "auto" | "own" | "tinyfish" | "exa" | "tavily" | "free";
export type KeyedService = "tinyfish" | "exa" | "tavily" | "firecrawl";

export interface Note {
  setting: keyof Settings;
  kind: "info" | "warning";
  text: string;
  fix_label: string | null;
  fix: Partial<Settings> | null;
}

export interface Engine {
  state: "running" | "loading" | "stopped" | "failed";
  model: string | null;
  error: string | null;
  managed: boolean;
  context: number | null;
  restart: string | null;
}

export interface ModelOption {
  file: string;
  name: string;
  size: number;
  context: number | null;
  tools: boolean | null;
  thinking: boolean | null;
  fits: boolean;
  summary: string;
}

export interface Everything {
  settings: Settings;
  defaults: Settings;
  abilities: {
    thinking: boolean;
    tools: boolean;
    market_data: boolean;
    code_tool: boolean;
    auto_sync: boolean;
    context: number;
    web: boolean;
    library: boolean;
  };
  notes: Note[];
  engine: Engine;
  engine_away: string | null; // who runs the model, if not this computer
  engine_key: boolean;
  engine_model: string | null;
  engine_offers: {
    id: string;
    name: string;
    context: number | null;
    tools: boolean | null;
    thinking: boolean | null;
  }[];
  engine_places: string[]; // other addresses to switch to
  engine_build: string | null;
  model_file: string | null;
  models: ModelOption[];
  plan: { fits: boolean; device: string; context: number; needed: number; summary: string; problem: string | null } | null;
  memory: Record<"ram_free" | "ram_total" | "gpu_free" | "gpu_total", number | null>;
  data_dir: string;
  models_dir: string;
  key_place: "keyring" | "file";
  searches: { id: SearchService; name: string }[]; // in the order they are tried
  keys: Record<KeyedService, boolean>;
}

export const getSettings = () => request<Everything>("/api/settings");
export const changeSettings = (patch: Partial<Settings>) =>
  request<Everything>("/api/settings", "PATCH", patch);
export const getEngine = () => request<Engine>("/api/engine");
export const startEngine = () => request<unknown>("/api/engine/start", "POST", {});
export const stopEngine = () => request<unknown>("/api/engine/stop", "POST");
export interface HardwareReading {
  ram: { used: number; free: number; total: number } | null; // MiB, as are the others
  cards: { name: string; load: number | null; used: number; free: number; total: number; engine: number }[];
  running: boolean;
  engine_ram: number;
  away: string | null;
}
export const getHardware = () => request<HardwareReading>("/api/hardware");
export const openModelsFolder = () => request<unknown>("/api/engine/models/open", "POST");
export const saveEngineKey = (key: string) => request<Everything>("/api/engine/key", "PUT", { key });
export const removeEngineKey = () => request<Everything>("/api/engine/key", "DELETE");
export const saveServiceKey = (service: KeyedService, key: string) =>
  request<Everything>(`/api/keys/${service}`, "PUT", { key });
export const removeServiceKey = (service: KeyedService) => request<Everything>(`/api/keys/${service}`, "DELETE");

// --- Money ---

export type AccountKind = "cash" | "savings" | "credit" | "loan" | "investment" | "other";

export interface Account {
  id: number;
  institution: string;
  name: string;
  kind: AccountKind;
  currency: string;
  balance: number;
  available: number | null;
  balance_date: string;
  owed: boolean;
  hidden: boolean;
  by_hand: boolean;
}

export interface Connection {
  kind: "simplefin" | "sample";
  connected_at: string;
  last_sync: string | null;
  last_error: string | null;
  notices: string[];
  accounts: number;
}

export interface Point {
  date: string;
  value: number;
}

export interface Month {
  month: string;
  income: number;
  spending: number;
  categories: { category: string; amount: number }[];
  partial: boolean;
}

export interface Recurring {
  merchant: string;
  category: string;
  cadence: string;
  amount: number;
  monthly: number;
  last: string | null;
  next: string | null;
  was: number | null;
  choice: { cadence: string | null; amount: number | null; due: string | null };
  quiet: boolean;
}

export interface Payee {
  merchant: string;
  amount: number;
  last: string;
}

export interface Budget {
  category: string;
  monthly: number;
  spent: number;
  left: number;
}

export interface MoneyOverview {
  connection: Connection | null;
  totals: {
    net_worth: number;
    cash: number;
    invested: number;
    owed: number;
    currency: string;
    other_currencies: string[];
  };
  accounts: Account[];
  months: Month[];
  pace: {
    this_month: number;
    last_month_same_day: number;
    last_month: number;
    comparable: boolean;
  };
  cash: Point[];
  net_worth: Point[];
  recurring: Recurring[];
  budgets: Budget[];
  notices: { kind: "budget" | "price" | "duplicate"; text: string; merchant: string | null }[];
  categories: string[];
  history_from: string | null;
}

export interface Transaction {
  id: number;
  date: string;
  amount: number;
  merchant: string;
  description: string;
  category: string;
  pending: boolean;
  account: string;
  currency: string;
}

export interface TransactionFilter {
  search: string;
  category: string;
  account?: number;
  period: string; // a month as 2026-12, the last so many days as 30d, or empty for all
}

export const getMoney = () => request<MoneyOverview>("/api/money");
export const getTransactions = (filter: TransactionFilter, offset = 0, limit = 100) =>
  request<{ items: Transaction[]; count: number; total: number }>(
    `/api/money/transactions${query({ ...filter, offset, limit })}`,
  );
export const setCategory = (id: number, category: string, every: boolean) =>
  request<{ changed: number }>(`/api/money/transactions/${id}`, "PATCH", { category, every });
export const changeAccount = (
  id: number,
  change: Partial<Pick<Account, "name" | "kind" | "owed" | "hidden" | "balance">>,
) => request<unknown>(`/api/money/accounts/${id}`, "PATCH", change);
export const addAccount = (account: Pick<Account, "name" | "kind" | "balance">) =>
  request<unknown>("/api/money/accounts", "POST", account);
export const removeAccount = (id: number) => request<void>(`/api/money/accounts/${id}`, "DELETE");
export const saveBill = (change: {
  merchant: string;
  wanted?: boolean;
  cadence?: string | null;
  amount?: number | null;
  due?: string | null;
}) => request<unknown>("/api/money/bills", "PUT", change);
export const getPayees = () => request<Payee[]>("/api/money/payees");
export const setBudget = (category: string, monthly: number | null) =>
  request<unknown>("/api/money/budgets", "PUT", { category, monthly });
export const connectBank = (token: string) =>
  request<Connection>("/api/money/connect", "POST", { token });
export const syncBank = () => request<Connection>("/api/money/sync", "POST");
export const disconnectBank = () => request<void>("/api/money/connection", "DELETE");
export const loadSample = () => request<unknown>("/api/money/sample", "POST");

// --- Portfolio ---

export interface Position {
  symbol: string;
  name: string;
  kind: string;
  sector: string;
  accounts: string[];
  shares: number;
  price: number | null;
  value: number;
  weight: number;
  cost: number | null;
  gain: number | null;
  gain_rate: number | null;
  day_change: number | null;
  day_rate: number | null;
}

export interface Part {
  label: string;
  name: string;
  value: number;
}

export interface Slice {
  name: string;
  value: number;
  weight: number;
  holdings: Part[];
}

export interface Portfolio {
  currency: string;
  value: number;
  cost: number | null;
  gain: number | null;
  gain_rate: number | null;
  cost_coverage: number;
  day_change: number | null;
  day_rate: number | null;
  positions: Position[];
  by_kind: Slice[];
  by_sector: Slice[];
  by_account: Slice[];
  top_weight: number;
  top_five_weight: number;
  market_open: boolean | null;
  prices: "live" | "last sync";
  as_of: string | null;
  accounts: Account[];
}

export interface TypedHolding {
  id: number;
  symbol: string;
  name: string;
  shares: number;
  cost_per_share: number | null;
  price: number | null;
  account: string;
}

export interface PortfolioPageData {
  portfolio: Portfolio;
  typed: TypedHolding[];
  market_data: boolean;
  connection: Connection | null;
}

export interface PortfolioPerformance {
  since: string;
  portfolio: Point[];
  benchmark: Point[];
  covered: number;
  change: number;
  benchmark_change: number;
  days: number;
  volatility: number | null;
  beta: number | null;
  worst_drop: number;
}

export type Period = "1m" | "3m" | "6m" | "1y" | "5y" | "all";

export const getPortfolio = (refresh = false) =>
  request<PortfolioPageData>(`/api/portfolio${refresh ? "?refresh=true" : ""}`);
export const getPortfolioPerformance = (period: Period) =>
  request<PortfolioPerformance | null>(`/api/portfolio/performance?period=${period}`);
export type FactUnit = "price" | "money" | "percent" | "number" | "date" | "text";
export interface Details {
  symbol: string;
  name: string;
  kind: string;
  currency: string;
  sector: string;
  industry: string;
  about: string;
  facts: { name: string; value: number | string; unit: FactUnit }[];
  source: string;
  fetched_at: string;
}
export const getDetails = (symbol: string, kind: string) =>
  request<Details>(`/api/portfolio/details${query({ symbol, kind })}`);
export const getPrices = (symbol: string, kind: string, period: Exclude<Period, "all">) =>
  request<Point[]>(`/api/portfolio/prices${query({ symbol, kind, period })}`);
export const addHolding = (holding: {
  symbol: string;
  shares: number;
  cost_per_share?: number;
  price?: number;
}) => request<{ id: number }>("/api/portfolio/holdings", "POST", holding);
export const removeHolding = (id: number) =>
  request<void>(`/api/portfolio/holdings/${id}`, "DELETE");
