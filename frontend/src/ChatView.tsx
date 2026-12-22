// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";

import { getConversation, sendMessage } from "./api";
import type { Delta, Message } from "./api";

interface Props {
  conversationId: string;
  onChanged: () => void;
}

const SUGGESTIONS = [
  "What is an emergency fund?",
  "Explain how an index fund works",
  "Help me plan a monthly budget",
];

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
      <div className="scroller">
        <div className="thread">
          {messages.length === 0 && !streaming && (
            <div className="empty">
              <img src="/logo.svg" alt="" />
              <h1>What do you want to look into?</h1>
              <p className="hint">Private, and running on your computer.</p>
              <div className="suggestions">
                {SUGGESTIONS.map((text) => (
                  <button key={text} type="button" onClick={() => setInput(text)}>
                    {text}
                  </button>
                ))}
              </div>
            </div>
          )}
          {messages.map((m) => (
            <MessageBubble key={m.id} role={m.role} content={m.content} reasoning={m.reasoning} />
          ))}
          {draft && <MessageBubble role="assistant" live {...draft} />}
          {error && <p className="error">{error}</p>}
          <div ref={bottom} />
        </div>
      </div>
      <div className="composer-wrap">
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
            rows={1}
            autoFocus
          />
          <button
            type="submit"
            className={streaming ? "stop" : ""}
            aria-label={streaming ? "Stop" : "Send"}
            disabled={!streaming && !input.trim()}
          >
            {streaming ? (
              <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
                <rect width="14" height="14" rx="3" fill="currentColor" />
              </svg>
            ) : (
              <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
                <path
                  d="M9 14V4M4.5 8.5 9 4l4.5 4.5"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            )}
          </button>
        </form>
        <p className="footnote">Enter to send, Shift+Enter for a new line.</p>
      </div>
    </section>
  );
}
