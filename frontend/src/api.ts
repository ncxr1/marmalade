// SPDX-License-Identifier: AGPL-3.0-or-later
import { parseSSE } from "./sse";

export interface Conversation {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface Message {
  id: number;
  role: "user" | "assistant";
  content: string;
  reasoning: string;
  created_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
}

export interface Delta {
  content: string;
  reasoning: string;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
  return (response.status === 204 ? undefined : await response.json()) as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const listConversations = () => request<Conversation[]>("/api/conversations");
export const createConversation = () =>
  request<Conversation>("/api/conversations", { method: "POST" });
export const getConversation = (id: string) =>
  request<ConversationDetail>(`/api/conversations/${id}`);
export const renameConversation = (id: string, title: string) =>
  request<{ title: string }>(`/api/conversations/${id}`, json("PATCH", { title }));
export const deleteConversation = (id: string) =>
  request<void>(`/api/conversations/${id}`, { method: "DELETE" });

export interface Settings {
  temperature: number;
  thinking: boolean;
  system_prompt: string;
  engine_url: string;
}

export interface SettingsView {
  settings: Settings;
  defaults: Settings;
  data_dir: string;
}

export const getSettings = () => request<SettingsView>("/api/settings");
export const saveSettings = (settings: Settings) =>
  request<SettingsView>("/api/settings", json("PUT", settings));

export interface EngineStatus {
  online: boolean;
  model: string | null;
  state: "running" | "loading" | "stopped" | "failed";
  error: string | null;
}

export async function getEngine(): Promise<EngineStatus> {
  try {
    return await request<EngineStatus>("/api/engine");
  } catch {
    return { online: false, model: null, state: "stopped", error: null };
  }
}

export interface EngineOption {
  id: string;
  name: string;
  ready: boolean;
  note: string | null;
}

export interface ModelOption {
  file: string;
  name: string;
  size: number;
}

export interface EngineList {
  engines: EngineOption[];
  models: ModelOption[];
  engine: string;
  model_file: string | null;
  device: "gpu" | "cpu";
  managed: boolean;
}

export const listEngines = () => request<EngineList>("/api/engines");

/** POST that turns the server's error message into a thrown Error. */
async function act(url: string, body?: unknown): Promise<void> {
  const response = await fetch(url, body === undefined ? { method: "POST" } : json("POST", body));
  if (response.ok) return;
  let message = `${response.status} ${response.statusText}`;
  try {
    const detail = ((await response.json()) as { detail?: unknown }).detail;
    if (typeof detail === "string") message = detail;
  } catch {
    // keep the status line
  }
  throw new Error(message);
}

export const startEngine = (engine: string, model_file: string, device: "gpu" | "cpu") =>
  act("/api/engine/start", { engine, model_file, device });
export const stopEngine = () => act("/api/engine/stop");

/**
 * Send a message and hand each piece of the reply to `onDelta` as it arrives.
 * Resolves with an error message if the engine failed, or null on success.
 * Rejects with an AbortError when `signal` is aborted (the stop button).
 */
export async function sendMessage(
  conversationId: string,
  content: string,
  signal: AbortSignal,
  onDelta: (delta: Delta) => void,
): Promise<string | null> {
  const response = await fetch(`/api/conversations/${conversationId}/messages`, {
    ...json("POST", { content }),
    signal,
  });
  if (!response.ok || !response.body) throw new Error(`${response.status} ${response.statusText}`);

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let error: string | null = null;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    const parsed = parseSSE(buffer + decoder.decode(value, { stream: true }));
    buffer = parsed.rest;
    for (const { event, data } of parsed.events) {
      if (event === "delta") onDelta(data as Delta);
      else if (event === "error") error = (data as { message: string }).message;
    }
  }
  return error;
}
