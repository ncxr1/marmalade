// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import type { Conversation } from "./api";
import { ConfirmDialog } from "./ConfirmDialog";

interface Props {
  conversations: Conversation[];
  activeId: string | null;
  settingsOpen: boolean;
  onSettings: () => void;
  onSelect: (id: string) => void;
  onNew: () => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
}

const DAY = 24 * 60 * 60 * 1000;

function bucket(updated: string): string {
  const startOfToday = new Date().setHours(0, 0, 0, 0);
  const age = startOfToday - new Date(updated).getTime();
  if (age < 0) return "Today";
  if (age < DAY) return "Yesterday";
  if (age < 7 * DAY) return "Previous 7 days";
  if (age < 30 * DAY) return "Previous 30 days";
  return "Older";
}

function group(conversations: Conversation[]): [string, Conversation[]][] {
  const groups = new Map<string, Conversation[]>();
  for (const c of conversations) {
    const key = bucket(c.updated_at);
    groups.set(key, [...(groups.get(key) ?? []), c]);
  }
  return [...groups];
}

export function Sidebar({
  conversations,
  activeId,
  settingsOpen,
  onSettings,
  onSelect,
  onNew,
  onRename,
  onDelete,
}: Props) {
  const [editing, setEditing] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [deleting, setDeleting] = useState<Conversation | null>(null);

  function finishRename(id: string, save: boolean) {
    setEditing(null);
    if (save && title.trim()) onRename(id, title.trim());
  }

  return (
    <aside className="sidebar">
      <div className="brand">
        <img src="/logo.svg" alt="" width={22} height={22} />
        <strong>Marmalade</strong>
      </div>
      <button className="new" onClick={onNew}>
        <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
          <path
            d="M2.5 13.5 3 10l7.6-7.6a1.4 1.4 0 0 1 2 2L5 12l-3.5.5ZM9.5 3.5l2 2"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.3"
            strokeLinejoin="round"
          />
        </svg>
        New chat
      </button>
      <nav className="history">
        {group(conversations).map(([label, items]) => (
          <section key={label}>
            <h2>{label}</h2>
            <ul>
              {items.map((c) => (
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
                          title="Rename"
                          onClick={() => {
                            setTitle(c.title);
                            setEditing(c.id);
                          }}
                        >
                          <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
                            <path
                              d="M2.5 13.5 3 10l7.6-7.6a1.4 1.4 0 0 1 2 2L5 12l-3.5.5Z"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="1.3"
                              strokeLinejoin="round"
                            />
                          </svg>
                        </button>
                        <button
                          aria-label={`Delete ${c.title}`}
                          title="Delete"
                          onClick={() => setDeleting(c)}
                        >
                          <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
                            <path
                              d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 8.5h5.8l.6-8.5"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="1.3"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            />
                          </svg>
                        </button>
                      </span>
                    </>
                  )}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </nav>
      <button className={settingsOpen ? "settings-link active" : "settings-link"} onClick={onSettings}>
        <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
          <path
            d="M13.34 6.67 L15.10 6.82 L15.10 9.18 L13.34 9.33 L12.71 10.84 L13.86 12.19 L12.19 13.86 L10.84 12.71 L9.33 13.34 L9.18 15.10 L6.82 15.10 L6.67 13.34 L5.16 12.71 L3.81 13.86 L2.14 12.19 L3.29 10.84 L2.66 9.33 L0.90 9.18 L0.90 6.82 L2.66 6.67 L3.29 5.16 L2.14 3.81 L3.81 2.14 L5.16 3.29 L6.67 2.66 L6.82 0.90 L9.18 0.90 L9.33 2.66 L10.84 3.29 L12.19 2.14 L13.86 3.81 L12.71 5.16Z"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.2"
            strokeLinejoin="round"
          />
          <circle cx="8" cy="8" r="2.1" fill="none" stroke="currentColor" strokeWidth="1.2" />
        </svg>
        Settings
      </button>
      {deleting && (
        <ConfirmDialog
          title="Delete chat?"
          body={`"${deleting.title}" and its messages will be deleted from this computer.`}
          confirmLabel="Delete"
          danger
          onCancel={() => setDeleting(null)}
          onConfirm={() => {
            onDelete(deleting.id);
            setDeleting(null);
          }}
        />
      )}
    </aside>
  );
}
