// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from "react";

import { listConversations } from "./api";
import type { Conversation } from "./api";
import { Icon } from "./icons";
import type { IconName } from "./icons";
import type { Route } from "./route";
import { useBusy } from "./threads";
import { Confirm, IconButton, Menu } from "./ui";

const DAY = 24 * 60 * 60 * 1000;

export function bucket(updated: string, now = new Date()): string {
  const midnight = new Date(now).setHours(0, 0, 0, 0);
  const time = new Date(updated).getTime();
  if (time >= midnight) return "Today";
  if (time >= midnight - DAY) return "Yesterday";
  if (time >= midnight - 7 * DAY) return "Last 7 days";
  if (time >= midnight - 30 * DAY) return "Last 30 days";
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

function ChatRow({
  chat,
  active,
  onOpen,
  onRename,
  onDelete,
}: {
  chat: Conversation;
  active: boolean;
  onOpen: () => void;
  onRename: (title: string) => void;
  onDelete: () => void;
}) {
  const [title, setTitle] = useState<string | null>(null);
  const busy = useBusy(chat.id);
  if (title !== null) {
    const save = () => {
      if (title.trim() && title.trim() !== chat.title) onRename(title.trim());
      setTitle(null);
    };
    return (
      <li>
        <input
          className="rename"
          value={title}
          autoFocus
          aria-label="Chat name"
          onChange={(event) => setTitle(event.target.value)}
          onBlur={save}
          onKeyDown={(event) => {
            if (event.key === "Enter") save();
            if (event.key === "Escape") setTitle(null);
          }}
        />
      </li>
    );
  }
  return (
    <li className={active ? "active" : ""}>
      <button type="button" className="row" onClick={onOpen} aria-current={active ? "page" : undefined} data-tip={chat.title}>
        <span>{chat.title}</span>
        {busy && <i className="busy" aria-label="Writing" />}
      </button>
      <Menu label="More" align="right" button={<Icon name="more" size={16} />}>
        {(close) => (
          <>
            <button
              type="button"
              className="menu-item"
              onClick={() => {
                close();
                setTitle(chat.title);
              }}
            >
              <Icon name="edit" size={16} />
              <span>Rename</span>
            </button>
            <button
              type="button"
              className="menu-item danger"
              onClick={() => {
                close();
                onDelete();
              }}
            >
              <Icon name="trash" size={16} />
              <span>Delete</span>
            </button>
          </>
        )}
      </Menu>
    </li>
  );
}

interface Props {
  conversations: Conversation[];
  route: Route;
  onRoute: (route: Route) => void;
  onHide: () => void;
  onSettings: () => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
}

export function Sidebar({ conversations, route, onRoute, onHide, onSettings, onRename, onDelete }: Props) {
  const [deleting, setDeleting] = useState<Conversation | null>(null);
  const [search, setSearch] = useState<string | null>(null);
  const [found, setFound] = useState<Conversation[]>([]);
  const wanted = search?.trim() ?? "";

  useEffect(() => {
    if (!wanted) return;
    let current = true;
    const timer = setTimeout(() => {
      void listConversations(wanted).then((result) => current && setFound(result));
    }, 150);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [wanted, conversations]);

  const shown = wanted ? found : conversations;
  const link = (icon: IconName, name: string, to: Route, active: boolean) => (
    <button type="button" className={`row ${active ? "active" : ""}`} onClick={() => onRoute(to)} aria-current={active ? "page" : undefined}>
      <Icon name={icon} />
      <span>{name}</span>
    </button>
  );

  return (
    <aside className="sidebar">
      <header>
        <img src="/logo.svg" alt="Marmalade" width={26} height={26} />
        <IconButton icon="sidebar" label="Hide sidebar" onClick={onHide} />
      </header>
      <nav>
        {link("edit", "New chat", { page: "chat", id: null }, route.page === "chat" && !route.id)}
        {search === null ? (
          <button type="button" className="row" onClick={() => setSearch("")}>
            <Icon name="search" />
            <span>Search chats</span>
          </button>
        ) : (
          <label className="search">
            <Icon name="search" />
            <input
              type="text"
              value={search}
              autoFocus
              placeholder="Search chats"
              aria-label="Search chats"
              onChange={(event) => setSearch(event.target.value)}
              onKeyDown={(event) => event.key === "Escape" && setSearch(null)}
            />
            <IconButton icon="close" label="Close search" size={14} onClick={() => setSearch(null)} />
          </label>
        )}
        {link("money", "Money", { page: "money" }, route.page === "money")}
        {link("portfolio", "Portfolio", { page: "portfolio" }, route.page === "portfolio")}
      </nav>
      <div className="history">
        {group(shown).map(([name, chats]) => (
          <section key={name}>
            <h2>{name}</h2>
            <ul>
              {chats.map((chat) => (
                <ChatRow
                  key={chat.id}
                  chat={chat}
                  active={route.page === "chat" && route.id === chat.id}
                  onOpen={() => onRoute({ page: "chat", id: chat.id })}
                  onRename={(title) => onRename(chat.id, title)}
                  onDelete={() => setDeleting(chat)}
                />
              ))}
            </ul>
          </section>
        ))}
        {wanted && !shown.length && <p>No chats found.</p>}
      </div>
      <footer>
        <button type="button" className="row" onClick={onSettings}>
          <Icon name="settings" />
          <span>Settings</span>
        </button>
      </footer>
      {deleting && (
        <Confirm
          title="Delete this chat?"
          text={`"${deleting.title}" will be gone for good.`}
          action="Delete"
          onConfirm={() => onDelete(deleting.id)}
          onClose={() => setDeleting(null)}
        />
      )}
    </aside>
  );
}
