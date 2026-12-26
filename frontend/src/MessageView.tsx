// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useRef, useState } from "react";

import type { Figures, Message } from "./api";
import { Icon } from "./icons";
import { Markdown } from "./markdown";
import { StepList, View, belongsWithAnswer } from "./StepList";
import type { Reply } from "./threads";
import { IconButton } from "./ui";

function Copy({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(timer);
  }, [copied]);
  return (
    <IconButton
      icon={copied ? "check" : "copy"}
      label={copied ? "Copied" : "Copy"}
      size={16}
      onClick={() => void navigator.clipboard.writeText(text).then(() => setCopied(true))}
    />
  );
}

function FigureCheck({ figures: { missing, links = [] } }: { figures: Figures }) {
  if (!missing.length && !links.length) {
    return (
      <p className="figure-check">
        <Icon name="check" size={14} /> Figures match what was looked up
      </p>
    );
  }
  return (
    <div className="figure-check warn">
      <Icon name="warning" size={14} />
      <div>
        {missing.length > 0 && <p>Its own figures, not from anything it looked up: {missing.join(", ")}</p>}
        {links.length > 0 && <p>Its own links, not from anything it looked up: {links.join(", ")}</p>}
      </div>
    </div>
  );
}

function Thoughts({ text, live, status }: { text: string; live: boolean; status?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="thoughts">
      <button type="button" className="disclosure" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className={live ? "shimmer" : ""}>{live ? status || "Thinking" : "Thought it through"}</span>
        <Icon name={open ? "down" : "right"} size={14} />
      </button>
      {open && <p>{text.trim()}</p>}
    </div>
  );
}

export function UserMessage({
  message,
  onEdit,
}: {
  message: Message;
  onEdit?: (text: string) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const editing = draft !== null;
  useEffect(() => {
    if (!editing || !field.current) return;
    field.current.focus();
    field.current.setSelectionRange(field.current.value.length, field.current.value.length);
  }, [editing]);

  if (draft !== null) {
    const send = () => {
      if (!draft.trim()) return;
      onEdit?.(draft.trim());
      setDraft(null);
    };
    return (
      <form
        className="message user editing"
        onSubmit={(event) => {
          event.preventDefault();
          send();
        }}
      >
        <textarea
          ref={field}
          value={draft}
          rows={Math.min(10, draft.split("\n").length + 1)}
          aria-label="Edit message"
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Escape") setDraft(null);
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              send();
            }
          }}
        />
        <footer>
          <button type="button" className="button" onClick={() => setDraft(null)}>
            Cancel
          </button>
          <button type="submit" className="button primary" disabled={!draft.trim()}>
            Send
          </button>
        </footer>
      </form>
    );
  }
  return (
    <div className="message user">
      <p>{message.content}</p>
      <div className="actions">
        <Copy text={message.content} />
        {onEdit && message.id > 0 && (
          <IconButton icon="edit" label="Edit" size={16} onClick={() => setDraft(message.content)} />
        )}
      </div>
    </div>
  );
}

export function AssistantMessage({
  reply,
  live = false,
  last = false,
  onRetry,
}: {
  reply: Pick<Reply, "content" | "reasoning" | "steps" | "figures"> & { status?: string };
  live?: boolean;
  last?: boolean;
  onRetry?: () => void;
}) {
  const waiting = live && !reply.content && !reply.steps.some((step) => step.ok === undefined);
  return (
    <div className={`message assistant ${last ? "last" : ""}`}>
      {reply.reasoning.trim() && <Thoughts text={reply.reasoning} live={waiting} status={reply.status} />}
      <StepList steps={reply.steps} answer={reply.content} live={live} />
      {waiting && !reply.reasoning.trim() && (
        <p className="waiting" role="status">
          {reply.status ? <span className="shimmer">{reply.status}</span> : <i aria-label="Working on it" />}
        </p>
      )}
      {reply.steps.filter((step) => belongsWithAnswer(step, reply.content)).map((step) => (
        <View key={step.id} view={step.view!} />
      ))}
      {reply.content && <Markdown text={reply.content} live={live} />}
      {!live && reply.figures && <FigureCheck figures={reply.figures} />}
      {!live && (
        <div className="actions">
          {reply.content && <Copy text={reply.content} />}
          {onRetry && <IconButton icon="retry" label="Answer again" size={16} onClick={onRetry} />}
        </div>
      )}
    </div>
  );
}
