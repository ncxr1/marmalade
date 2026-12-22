// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";

import { getConversation, sendMessage } from "./api";
import type { Delta, EngineStatus, Message } from "./api";
import { Markdown } from "./markdown";
import { ModelPicker } from "./ModelPicker";

interface Props {
  conversationId: string;
  title: string;
  engine: EngineStatus;
  onChanged: () => void;
  onEngineChanged: () => void;
  onSettings: () => void;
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

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="copy"
      title="Copy"
      aria-label="Copy reply"
      onClick={() => {
        void navigator.clipboard.writeText(text).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        });
      }}
    >
      {copied ? (
        "Copied"
      ) : (
        <svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true">
          <rect
            x="5.5"
            y="5.5"
            width="8"
            height="8"
            rx="1.6"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.3"
          />
          <path
            d="M10.5 5.5V4a1.5 1.5 0 0 0-1.5-1.5H4A1.5 1.5 0 0 0 2.5 4v5A1.5 1.5 0 0 0 4 10.5h1.5"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.3"
          />
        </svg>
      )}
    </button>
  );
}

function MessageBubble({ role, content, reasoning, live }: Delta & { role: string; live?: boolean }) {
  if (role === "user") {
    return (
      <div className="message user">
        <p className="text">{content}</p>
      </div>
    );
  }
  return (
    <div className="message assistant">
      <img className="avatar" src="/logo.svg" alt="" width={22} height={22} />
      <div className="body">
        {reasoning && (
          <details className="thinking" open={live && !content}>
            <summary>{live && !content ? "Thinking…" : "Thought process"}</summary>
            <p>{reasoning}</p>
          </details>
        )}
        {content && (
          <div className={live ? "streaming" : undefined}>
            <Markdown text={content} />
          </div>
        )}
        {live && !content && !reasoning && <span className="typing" aria-label="Thinking" />}
        {!live && content && <CopyButton text={content} />}
      </div>
    </div>
  );
}

export function ChatView({ conversationId, title, engine, onChanged, onEngineChanged, onSettings }: Props) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState<Delta | null>(null);
  const [input, setInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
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
    const box = scroller.current;
    if (box && pinned.current) box.scrollTop = box.scrollHeight;
  }, [messages, draft]);

  async function send() {
    const text = input.trim();
    if (!text || streaming) return;
    setInput("");
    setError(null);
    pinned.current = true;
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

  const empty = messages.length === 0 && !streaming;

  const composer = (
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
        placeholder="Ask Marmalade anything"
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
          <svg width="16" height="16" viewBox="0 0 18 18" aria-hidden="true">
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
  );

  return (
    <section className="chat">
      <header className="topbar">
        <ModelPicker engine={engine} onChanged={onEngineChanged} onSettings={onSettings} />
        {!empty && <h1>{title}</h1>}
      </header>
      {empty ? (
        <div className="welcome">
          <img src="/logo.svg" alt="" />
          <h2>How can I help you today?</h2>
          <div className="composer-wrap">{composer}</div>
          <div className="suggestions">
            {SUGGESTIONS.map((text) => (
              <button key={text} type="button" onClick={() => setInput(text)}>
                {text}
              </button>
            ))}
          </div>
          {error && <p className="error">{error}</p>}
        </div>
      ) : (
        <>
          <div
            className="scroller"
            ref={scroller}
            onScroll={(event) => {
              const box = event.currentTarget;
              pinned.current = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
            }}
          >
            <div className="thread">
              {messages.map((m) => (
                <MessageBubble key={m.id} role={m.role} content={m.content} reasoning={m.reasoning} />
              ))}
              {draft && <MessageBubble role="assistant" live {...draft} />}
              {error && <p className="error">{error}</p>}
            </div>
          </div>
          <div className="composer-wrap">{composer}</div>
        </>
      )}
    </section>
  );
}
