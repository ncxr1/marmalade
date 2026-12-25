// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useSyncExternalStore } from "react";

import { getConversation, streamReply } from "./api";
import type { Figures, Message, ReplyEvent, Step } from "./api";

// Conversations on screen and the replies being written. This lives outside the components, so
// a reply keeps going while the user looks at another page.

export interface Reply {
  content: string;
  reasoning: string;
  steps: Step[];
  figures: Figures | null;
  status: string; // what is happening before the first word, such as loading the model
}

export interface Thread {
  messages: Message[];
  loaded: boolean;
  reply: Reply | null; // while one is being written
  error: string | null;
  note: string | null; // something to know about the last reply
}

const EMPTY: Thread = { messages: [], loaded: false, reply: null, error: null, note: null };
const TRIMMED = "This chat is long, so its oldest messages were left out of this answer.";
const CUT_OFF = "The answer reached its length limit. Ask it to continue if it stops mid-way.";

const threads = new Map<string, Thread>();
const controllers = new Map<string, AbortController>();
const listeners = new Set<() => void>();
let changed: () => void = () => undefined;

/** Called when a chat gets a new message or a reply is done, to refresh the list of chats. */
export function onChatChanged(callback: () => void) {
  changed = callback;
}

function put(id: string, change: Partial<Thread>) {
  threads.set(id, { ...(threads.get(id) ?? EMPTY), ...change });
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function applyEvent(reply: Reply, { event, data }: ReplyEvent): Reply {
  switch (event) {
    case "status":
      return { ...reply, status: data.text };
    case "delta":
      return {
        ...reply,
        status: "",
        content: reply.content + data.content,
        reasoning: reply.reasoning + data.reasoning,
      };
    case "aside": // what it said before looking something up belongs with its thoughts
      return {
        ...reply,
        content: "",
        reasoning: `${reply.reasoning}${reply.reasoning ? "\n" : ""}${data.content}\n`,
      };
    case "retract":
      return { ...reply, content: "" };
    case "step": {
      const known = reply.steps.some((step) => step.id === data.id);
      return {
        ...reply,
        status: "",
        steps: known
          ? reply.steps.map((step) => (step.id === data.id ? data : step))
          : [...reply.steps, data],
      };
    }
    case "figures":
      return { ...reply, figures: data };
    default:
      return reply;
  }
}

async function load(id: string) {
  try {
    const { messages } = await getConversation(id);
    if (!threads.get(id)?.reply) put(id, { messages, loaded: true });
  } catch (error) {
    put(id, { loaded: true, error: (error as Error).message });
  }
}

let localId = -1;
const local = (role: Message["role"], content: string, reply?: Reply): Message => ({
  id: localId--,
  role,
  content,
  reasoning: reply?.reasoning ?? "",
  steps: reply?.steps.filter((step) => step.ok !== undefined) ?? [],
  figures: reply?.figures ?? null,
  created_at: "",
});

async function run(id: string, body: { content: string; replaces?: number } | null) {
  const before = threads.get(id) ?? EMPTY;
  if (before.reply) return;
  let shown = before.messages;
  if (body?.replaces !== undefined) {
    shown = shown.slice(0, shown.findIndex((message) => message.id === body.replaces));
  } else if (!body) {
    const last = shown.findLastIndex((message) => message.role === "user");
    shown = shown.slice(0, last + 1);
  }
  if (body) shown = [...shown, local("user", body.content)];

  let reply: Reply = { content: "", reasoning: "", steps: [], figures: null, status: "" };
  put(id, { messages: shown, loaded: true, reply, error: null, note: null });
  const controller = new AbortController();
  controllers.set(id, controller);
  let error: string | null = null;
  let note: string | null = null;
  let stopped = false;
  let accepted = false;
  try {
    await streamReply(id, body, controller.signal, (event) => {
      if (!accepted) changed(); // the message is saved, and a new chat has its title
      accepted = true;
      if (event.event === "error") error = event.data.message;
      else if (event.event === "trimmed") note = TRIMMED;
      else if (event.event === "cut_off") note = CUT_OFF;
      reply = applyEvent(reply, event);
      put(id, { reply });
    });
  } catch (caught) {
    if (caught instanceof DOMException && caught.name === "AbortError") stopped = true;
    else error = (caught as Error).message;
  }
  controllers.delete(id);
  // Show what arrived until the saved copy is loaded, so nothing flickers.
  const partial = reply.content || reply.steps.length ? [local("assistant", reply.content, reply)] : [];
  put(id, { messages: [...shown, ...partial], reply: null, error, note });
  // After a stop the server needs a moment to notice and save what it had.
  if (stopped) await new Promise((resolve) => setTimeout(resolve, 400));
  await load(id);
  changed();
}

export const ask = (id: string, content: string, replaces?: number) =>
  run(id, { content, replaces });
export const retry = (id: string) => run(id, null);
export const stop = (id: string) => controllers.get(id)?.abort();
export const forget = (id: string) => {
  stop(id);
  threads.delete(id);
};

export function useThread(id: string | null): Thread {
  const thread = useSyncExternalStore(subscribe, () => (id && threads.get(id)) || EMPTY);
  useEffect(() => {
    if (id && !threads.get(id)?.loaded) void load(id);
  }, [id]);
  return thread;
}

/** Whether a reply is being written in each chat, for the sidebar. */
export function useBusy(id: string): boolean {
  return useSyncExternalStore(subscribe, () => Boolean(threads.get(id)?.reply));
}
