// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from "react";

import { listConversations } from "./api";
import type { Conversation, Project } from "./api";
import { Icon } from "./icons";
import type { IconName } from "./icons";
import type { Route } from "./route";
import { useBusy } from "./threads";
import { Confirm, Dialog, IconButton, Menu } from "./ui";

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
  projects,
  onOpen,
  onRename,
  onMove,
  onDelete,
}: {
  chat: Conversation;
  active: boolean;
  projects: Project[];
  onOpen: () => void;
  onRename: (title: string) => void;
  onMove: (project: string) => void;
  onDelete: () => void;
}) {
  const [title, setTitle] = useState<string | null>(null);
  const [moving, setMoving] = useState(false);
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
        {(close) =>
          moving ? (
            <MoveList
              chat={chat}
              projects={projects}
              onChoose={(project) => {
                close();
                onMove(project);
              }}
              onGone={() => setMoving(false)}
            />
          ) : (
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
            {projects.length > 0 && (
              <button type="button" className="menu-item" onClick={() => setMoving(true)}>
                <Icon name="folder" size={16} />
                <span>Move to project</span>
              </button>
            )}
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
          )
        }
      </Menu>
    </li>
  );
}

/** The projects a chat can go in, shown in place of its menu. */
function MoveList({
  chat,
  projects,
  onChoose,
  onGone,
}: {
  chat: Conversation;
  projects: Project[];
  onChoose: (project: string) => void;
  onGone: () => void;
}) {
  // The next time the menu opens, it starts at the beginning.
  useEffect(() => onGone, []); // eslint-disable-line react-hooks/exhaustive-deps
  const choice = (id: string, name: string) => (
    <button key={id} type="button" className="menu-item" onClick={() => onChoose(id)}>
      <span>{name}</span>
      {(chat.project_id ?? "") === id && <Icon name="check" size={16} />}
    </button>
  );
  return (
    <>
      {choice("", "Not in a project")}
      {projects.map((project) => choice(project.id, project.name))}
    </>
  );
}

function NewProject({ onCreate, onClose }: { onCreate: (name: string) => Promise<void>; onClose: () => void }) {
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  return (
    <Dialog title="New project" className="confirm" onClose={onClose}>
      <h2>New project</h2>
      <p>Keeps chats about one thing together, with instructions they all follow.</p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void onCreate(name)
            .then(onClose)
            .catch((error: Error) => setProblem(error.message));
        }}
      >
        <label>
          Name
          <input
            type="text"
            value={name}
            autoFocus
            maxLength={100}
            placeholder="For example, Buying a house"
            onChange={(event) => setName(event.target.value)}
          />
        </label>
        {problem && <p className="problem">{problem}</p>}
        <footer>
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="button primary" disabled={!name.trim()}>
            Create
          </button>
        </footer>
      </form>
    </Dialog>
  );
}

interface Props {
  conversations: Conversation[];
  projects: Project[];
  route: Route;
  onRoute: (route: Route) => void;
  onHide: () => void;
  onSettings: () => void;
  onRename: (id: string, title: string) => void;
  onMove: (id: string, project: string) => void;
  onDelete: (id: string) => void;
  onNewProject: (name: string) => Promise<void>;
}

export function Sidebar({
  conversations,
  projects,
  route,
  onRoute,
  onHide,
  onSettings,
  onRename,
  onMove,
  onDelete,
  onNewProject,
}: Props) {
  const [deleting, setDeleting] = useState<Conversation | null>(null);
  const [adding, setAdding] = useState(false);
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

  // A chat in a project is listed with it. A search looks through all of them.
  const shown = wanted ? found : conversations.filter((chat) => !chat.project_id);
  const here =
    route.page === "project"
      ? route.id
      : route.page === "chat"
        ? conversations.find((chat) => chat.id === route.id)?.project_id
        : null;
  const list = (chats: Conversation[]) => (
    <ul>
      {chats.map((chat) => (
        <ChatRow
          key={chat.id}
          chat={chat}
          active={route.page === "chat" && route.id === chat.id}
          projects={projects}
          onOpen={() => onRoute({ page: "chat", id: chat.id })}
          onRename={(title) => onRename(chat.id, title)}
          onMove={(project) => onMove(chat.id, project)}
          onDelete={() => setDeleting(chat)}
        />
      ))}
    </ul>
  );
  const link = (icon: IconName, name: string, to: Route, active: boolean) => (
    <button type="button" className={`row ${active ? "active" : ""}`} onClick={() => onRoute(to)} aria-current={active ? "page" : undefined}>
      <Icon name={icon} />
      <span>{name}</span>
    </button>
  );

  return (
    <aside className="sidebar">
      <header>
        <button type="button" className="brand" onClick={() => onRoute({ page: "chat", id: null })}>
          <img src="/logo.svg" alt="" width={26} height={26} />
          Marmalade
        </button>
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
        {!wanted && (
          <section className="projects">
            <h2>Projects</h2>
            {projects.map((project) => {
              const inside = conversations.filter((chat) => chat.project_id === project.id);
              return (
                <div key={project.id}>
                  {link("folder", project.name, { page: "project", id: project.id }, route.page === "project" && route.id === project.id)}
                  {here === project.id && inside.length > 0 && list(inside)}
                </div>
              );
            })}
            <button type="button" className="row" onClick={() => setAdding(true)}>
              <Icon name="plus" />
              <span>New project</span>
            </button>
          </section>
        )}
        {group(shown).map(([name, chats]) => (
          <section key={name}>
            <h2>{name}</h2>
            {list(chats)}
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
      {adding && <NewProject onCreate={onNewProject} onClose={() => setAdding(false)} />}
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
