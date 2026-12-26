// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import { changeConversation, createConversation } from "./api";
import type { Mode, Place } from "./api";
import { Icon } from "./icons";
import { AssistantMessage, UserMessage } from "./MessageView";
import { useSettings } from "./settingsContext";
import { ask, retry, stop, useThread } from "./threads";

interface Props {
  id: string | null; // null: nothing said yet, and nothing saved
  mode: Mode;
  place?: Place;
  greeting: string;
  suggestions: Record<Mode, string[]>;
  onMode?: (mode: Mode) => void; // missing where the mode is fixed
  onCreated: (id: string) => void;
  project?: string; // the project a new chat goes in
  children?: ReactNode; // shown under the message box of a new chat, in place of the suggestions
}

function Composer({
  busy,
  mode,
  placeholder,
  onMode,
  onSend,
  onStop,
  text,
  onText,
}: {
  busy: boolean;
  mode: Mode;
  placeholder: string;
  onMode?: (mode: Mode) => void;
  onSend: () => void;
  onStop: () => void;
  text: string;
  onText: (text: string) => void;
}) {
  const field = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const box = field.current;
    if (!box) return;
    box.style.height = "auto";
    box.style.height = `${Math.min(box.scrollHeight, 220)}px`;
  }, [text]);
  const finance = mode === "finance";
  const { all, change } = useSettings();
  const web = all?.settings.web_search ?? false;
  return (
    <form
      className="composer"
      onSubmit={(event) => {
        event.preventDefault();
        if (busy) onStop();
        else onSend();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) field.current?.focus();
      }}
    >
      <textarea
        ref={field}
        value={text}
        rows={1}
        autoFocus
        aria-label="Message"
        placeholder={placeholder}
        onChange={(event) => onText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
          event.preventDefault();
          if (!busy) onSend();
        }}
      />
      <div className="composer-row">
        {onMode && (
          <button
            type="button"
            className="mode"
            aria-pressed={finance}
            data-tip={
              finance
                ? "Finance is on: it can look things up in your accounts"
                : "Turn on Finance to ask about your own accounts"
            }
            onClick={() => onMode(finance ? "chat" : "finance")}
          >
            <Icon name="portfolio" size={16} />
            Finance
          </button>
        )}
        {onMode && all && (
          <button
            type="button"
            className="mode"
            aria-pressed={web}
            data-tip={web ? "Web is on: it can search the internet when it needs to" : "Turn on Web to let it search the internet"}
            onClick={() => void change({ web_search: !web })}
          >
            <Icon name="globe" size={16} />
            Web
          </button>
        )}
        <button
          type="submit"
          className="send"
          aria-label={busy ? "Stop" : "Send"}
          data-tip={busy ? "Stop" : "Send"}
          disabled={!busy && !text.trim()}
        >
          {busy ? <i /> : <Icon name="up" size={18} />}
        </button>
      </div>
    </form>
  );
}

/** Says what stands in the way of an answer, with the button that fixes it. */
function Hurdle() {
  const { all, engine, open } = useSettings();
  if (!all || !engine) return null;
  const outside = all.settings.engine_source === "external";
  let text = "";
  if (outside && engine.state !== "running") {
    text = engine.error ?? `Nothing is answering at ${all.settings.engine_url}.`;
  } else if (outside && !engine.model) text = "Choose a model to start chatting.";
  else if (engine.state === "failed") text = "The model stopped by itself. Your next message starts it again.";
  else if (!outside && engine.state === "stopped") {
    if (!all.engine_build) text = "The engine that runs models on this computer isn't installed.";
    else if (!all.models.length) text = "There is no model yet.";
    else if (!all.model_file) text = "Choose a model to start chatting.";
  }
  if (!text && !outside && (engine.state === "stopped" || engine.restart) && all.plan && !all.plan.fits) {
    text = all.plan.problem ?? all.plan.summary;
  }
  if (!text) return null;
  return (
    <p className="hurdle">
      {text}{" "}
      <button type="button" className="text-button" onClick={() => open("model")}>
        Model settings
      </button>
    </p>
  );
}

export function Chat({ id, mode, place = "", greeting, suggestions, onMode, onCreated, project, children }: Props) {
  const thread = useThread(id);
  const { refresh } = useSettings();
  const [text, setText] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const top = useRef(0);
  const [pinned, setPinned] = useState(true);
  const busy = thread.reply !== null;
  const empty = !id || (thread.loaded && !thread.messages.length && !busy && !thread.error);

  useLayoutEffect(() => {
    const box = scroller.current;
    if (!box || !pinned) return;
    const follow = () => {
      box.scrollTop = box.scrollHeight;
    };
    follow();
    const frame = requestAnimationFrame(follow); // tables and charts have found their size by then
    return () => cancelAnimationFrame(frame);
  }, [thread, pinned]);

  // The model may have been started or stopped by an answer.
  useEffect(() => void refresh(), [busy, refresh]);

  async function send(message: string) {
    const content = message.trim();
    if (!content || busy) return;
    setText("");
    setProblem(null);
    setPinned(true);
    try {
      if (id) {
        void ask(id, content);
        return;
      }
      const created = await createConversation(mode, place, project);
      void ask(created.id, content);
      onCreated(created.id);
    } catch (error) {
      setText(content);
      setProblem((error as Error).message);
    }
  }

  const composer = (
    <div className="composer-area">
      <Hurdle />
      {problem && <p className="problem">{problem}</p>}
      <Composer
        busy={busy}
        mode={mode}
        placeholder={place ? greeting : mode === "finance" ? "Ask about your money" : "Ask anything"}
        text={text}
        onText={setText}
        onSend={() => void send(text)}
        onStop={() => id && stop(id)}
        onMode={
          onMode &&
          ((next) => {
            onMode(next);
            if (id) void changeConversation(id, { mode: next });
          })
        }
      />
    </div>
  );

  if (empty && children) {
    return (
      <div className="chat-start">
        {composer}
        {children}
      </div>
    );
  }

  if (empty) {
    return (
      <div className="chat empty">
        <h1>{greeting}</h1>
        {composer}
        <ul className="suggestions">
          {suggestions[mode].map((suggestion) => (
            <li key={suggestion}>
              <button type="button" onClick={() => void send(suggestion)}>
                {suggestion}
              </button>
            </li>
          ))}
        </ul>
      </div>
    );
  }

  const last = thread.messages[thread.messages.length - 1];
  const again = id && !busy && last ? () => void retry(id) : undefined;
  return (
    <div className="chat">
      <div
        className="scroller"
        ref={scroller}
        onScroll={({ currentTarget: box }) => {
          const near = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
          // Only scrolling up lets go of the bottom, not an answer that grew.
          if (near || box.scrollTop < top.current) setPinned(near);
          top.current = box.scrollTop;
        }}
      >
        <div className="thread">
          {thread.messages.map((message) =>
            message.role === "user" ? (
              <UserMessage
                key={message.id}
                message={message}
                onEdit={
                  id && !busy
                    ? (content) => {
                        setPinned(true);
                        void ask(id, content, message.id);
                      }
                    : undefined
                }
              />
            ) : (
              <AssistantMessage
                key={message.id}
                reply={message}
                last={message === last}
                onRetry={message === last ? again : undefined}
              />
            ),
          )}
          {thread.reply && <AssistantMessage reply={thread.reply} live />}
          {thread.note && <p className="thread-note">{thread.note}</p>}
          {thread.error && (
            <p className="problem">
              {thread.error}{" "}
              {again && last?.role === "user" && (
                <button type="button" className="text-button" onClick={again}>
                  Try again
                </button>
              )}
            </p>
          )}
        </div>
      </div>
      {!pinned && (
        <button type="button" className="to-end" aria-label="Go to the end" onClick={() => setPinned(true)}>
          <Icon name="down" size={18} />
        </button>
      )}
      {composer}
    </div>
  );
}
