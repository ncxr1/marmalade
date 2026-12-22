// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import type { Conversation } from "./api";

interface Props {
  conversations: Conversation[];
  activeId: string | null;
  engineOnline: boolean;
  onSelect: (id: string) => void;
  onNew: () => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
}

export function Sidebar({
  conversations,
  activeId,
  engineOnline,
  onSelect,
  onNew,
  onRename,
  onDelete,
}: Props) {
  const [editing, setEditing] = useState<string | null>(null);
  const [title, setTitle] = useState("");

  function finishRename(id: string, save: boolean) {
    setEditing(null);
    if (save && title.trim()) onRename(id, title.trim());
  }

  return (
    <aside className="sidebar">
      <div className="brand">
        <img src="/logo.svg" alt="" width={28} height={28} />
        <strong>Marmalade</strong>
      </div>
      <button className="new" onClick={onNew}>
        + New chat
      </button>
      <p className="label">Chats</p>
      <ul>
        {conversations.map((c) => (
          <li key={c.id} className={c.id === activeId ? "active" : ""}>
            {editing === c.id ? (
              <input
                autoFocus
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                onBlur={() => finishRename(c.id, false)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") finishRename(c.id, true);
                  if (event.key === "Escape") finishRename(c.id, false);
                }}
              />
            ) : (
              <>
                <button className="title" onClick={() => onSelect(c.id)} title={c.title}>
                  {c.title}
                </button>
                <span className="actions">
                  <button
                    aria-label={`Rename ${c.title}`}
                    onClick={() => {
                      setTitle(c.title);
                      setEditing(c.id);
                    }}
                  >
                    ✎
                  </button>
                  <button
                    aria-label={`Delete ${c.title}`}
                    onClick={() => {
                      if (window.confirm(`Delete "${c.title}"?`)) onDelete(c.id);
                    }}
                  >
                    ×
                  </button>
                </span>
              </>
            )}
          </li>
        ))}
      </ul>
      <p className="engine" data-online={engineOnline}>
        Engine: {engineOnline ? "online" : "offline"}
      </p>
    </aside>
  );
}
