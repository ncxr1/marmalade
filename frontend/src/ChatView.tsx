// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";

import { getConversation, sendMessage } from "./api";
import type { Delta, Message } from "./api";

interface Props {
  conversationId: string;
  onChanged: () => void;
}

const localMessage = (role: Message["role"], content: string, reasoning = ""): Message => ({
  id: -Date.now() - Math.random(),
  role,
  content,
  reasoning,
  created_at: "",
});

function MessageBubble({ role, content, reasoning, live }: Delta & { role: string; live?: boolean }) {
  return (
    <div className={`message ${role}`}>
      {reasoning && (
        <details className="thinking" open={live && !content}>
          <summary>{live && !content ? "Thinking…" : "Thought process"}</summary>
          <p>{reasoning}</p>
        </details>
      )}
      {content && <p className="text">{content}</p>}
      {live && !content && !reasoning && <p className="text dim">…</p>}
    </div>
  );
}

export function ChatView({ conversationId, onChanged }: Props) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState<Delta | null>(null);
  const [input, setInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const streaming = draft !== null;

  const load = useCallback(async () => {
    setMessages((await getConversation(conversationId)).messages);
  }, [conversationId]);

  useEffect(() => {
    let cancelled = false;
    void getConversation(conversationId).then((detail) => {
      if (!cancelled) setMessages(detail.messages);
    });
    return () => {
      cancelled = true;
      controller.current?.abort();
    };
  }, [conversationId]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [messages, draft]);

  async function send() {
    const text = input.trim();
    if (!text || streaming) return;
    setInput("");
    setError(null);
    setMessages((current) => [...current, localMessage("user", text)]);
    setDraft({ content: "", reasoning: "" });

    const abort = new AbortController();
    controller.current = abort;
    let latest: Delta = { content: "", reasoning: "" };
    try {
      const engineError = await sendMessage(conversationId, text, abort.signal, (delta) => {
        latest = {
          content: latest.content + delta.content,
          reasoning: latest.reasoning + delta.reasoning,
        };
        setDraft(latest);
      });
      if (engineError) setError(engineError);
      await load();
    } catch (caught) {
      if (caught instanceof DOMException && caught.name === "AbortError") {
        // Stopped by the user: keep what was written. The server saved it too.
        if (latest.content || latest.reasoning) {
          setMessages((current) => [
            ...current,
            localMessage("assistant", latest.content, latest.reasoning),
          ]);
        }
      } else {
        setError(String(caught));
      }
    } finally {
      controller.current = null;
      setDraft(null);
      onChanged();
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void send();
    }
  }

  return (
    <section className="chat">
      <div className="messages">
        {messages.length === 0 && !streaming && (
          <p className="empty">Ask something about your money.</p>
        )}
        {messages.map((m) => (
          <MessageBubble key={m.id} role={m.role} content={m.content} reasoning={m.reasoning} />
        ))}
        {draft && <MessageBubble role="assistant" live {...draft} />}
        {error && <p className="error">{error}</p>}
        <div ref={bottom} />
      </div>
      <form
        className="composer"
        onSubmit={(event) => {
          event.preventDefault();
          if (streaming) controller.current?.abort();
          else void send();
        }}
      >
        <textarea
          value={input}
          onChange={(event) => setInput(event.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Message Marmalade"
          rows={2}
          autoFocus
        />
        <button type="submit" className={streaming ? "stop" : ""} disabled={!streaming && !input.trim()}>
          {streaming ? "Stop" : "Send"}
        </button>
      </form>
    </section>
  );
}
