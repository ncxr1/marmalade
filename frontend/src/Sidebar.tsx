// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";
import type { ReactNode } from "react";

import type { Conversation } from "./api";
import { ConfirmDialog } from "./ConfirmDialog";
import { SECTIONS } from "./settingsSections";
import type { Section } from "./settingsSections";

interface Props {
  conversations: Conversation[];
  activeId: string | null;
  mode: "chat" | "settings";
  section: Section;
  onSection: (section: Section) => void;
  onSettings: () => void;
  onBack: () => void;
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

function Icon({ children }: { children: ReactNode }) {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
      <g fill="none" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round">
        {children}
      </g>
    </svg>
  );
}

const ICONS: Record<string, ReactNode> = {
  chat: <path d="M2.5 3.5h11v7h-6l-3 2.5v-2.5h-2z" />,
  search: (
    <>
      <circle cx="7" cy="7" r="4" />
      <path d="m10 10 3.5 3.5" />
    </>
  ),
  back: <path d="M9.5 3 4.5 8l5 5M5 8h8" />,
  gear: (
    <>
      <path d="M13.34 6.67 L15.10 6.82 L15.10 9.18 L13.34 9.33 L12.71 10.84 L13.86 12.19 L12.19 13.86 L10.84 12.71 L9.33 13.34 L9.18 15.10 L6.82 15.10 L6.67 13.34 L5.16 12.71 L3.81 13.86 L2.14 12.19 L3.29 10.84 L2.66 9.33 L0.90 9.18 L0.90 6.82 L2.66 6.67 L3.29 5.16 L2.14 3.81 L3.81 2.14 L5.16 3.29 L6.67 2.66 L6.82 0.90 L9.18 0.90 L9.33 2.66 L10.84 3.29 L12.19 2.14 L13.86 3.81 L12.71 5.16Z" />
      <circle cx="8" cy="8" r="2.1" />
    </>
  ),
  model: <path d="M8 2 13.5 5v6L8 14 2.5 11V5zM2.5 5 8 8l5.5-3M8 8v6" />,
  engine: (
    <>
      <rect x="2.5" y="3" width="11" height="4" rx="1" />
      <rect x="2.5" y="9" width="11" height="4" rx="1" />
      <path d="M5 5h.01M5 11h.01" />
    </>
  ),
  data: (
    <>
      <ellipse cx="8" cy="4" rx="5" ry="2" />
      <path d="M3 4v8c0 1.1 2.2 2 5 2s5-.9 5-2V4M3 8c0 1.1 2.2 2 5 2s5-.9 5-2" />
    </>
  ),
};

export function Sidebar({
  conversations,
  activeId,
  mode,
  section,
  onSection,
  onSettings,
  onBack,
  onSelect,
  onNew,
  onRename,
  onDelete,
}: Props) {
  const [editing, setEditing] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [deleting, setDeleting] = useState<Conversation | null>(null);
  const [searching, setSearching] = useState(false);
  const [query, setQuery] = useState("");

  function finishRename(id: string, save: boolean) {
    setEditing(null);
    if (save && title.trim()) onRename(id, title.trim());
  }

  const needle = query.trim().toLowerCase();
  const shown = needle ? conversations.filter((c) => c.title.toLowerCase().includes(needle)) : conversations;

  const brand = (
    <div className="brand">
      <img src="/logo.svg" alt="" width={22} height={22} />
      <strong>Marmalade</strong>
    </div>
  );

  if (mode === "settings") {
    return (
      <aside className="sidebar">
        {brand}
        <nav className="menu">
          <button onClick={onBack}>
            <Icon>{ICONS.back}</Icon>
            Back to chat
          </button>
        </nav>
        <h2 className="heading">Settings</h2>
        <nav className="menu">
          {SECTIONS.map(([id, label]) => (
            <button key={id} className={id === section ? "active" : ""} onClick={() => onSection(id)}>
              <Icon>{ICONS[id]}</Icon>
              {label}
            </button>
          ))}
        </nav>
      </aside>
    );
  }

  return (
    <aside className="sidebar">
      {brand}
      <nav className="menu">
        <button onClick={onNew}>
          <Icon>{ICONS.chat}</Icon>
          New chat
        </button>
        <button
          onClick={() => {
            setSearching((open) => !open);
            setQuery("");
          }}
        >
          <Icon>{ICONS.search}</Icon>
          Search
        </button>
        {searching && (
          <input
            className="search"
            autoFocus
            placeholder="Search chats"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Escape") {
                setSearching(false);
                setQuery("");
              }
            }}
          />
        )}
        <button onClick={onSettings}>
          <Icon>{ICONS.gear}</Icon>
          Settings
        </button>
      </nav>
      <nav className="history">
        {group(shown).map(([label, items]) => (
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
        {shown.length === 0 && needle && <p className="none">No chats match.</p>}
      </nav>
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
