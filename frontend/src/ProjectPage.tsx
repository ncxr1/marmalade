// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import type { Conversation, Mode, Project } from "./api";
import { Chat } from "./Chat";
import { ago } from "./format";
import { Icon } from "./icons";
import { ProjectFiles } from "./ProjectFiles";
import { Confirm, Menu } from "./ui";

/** One project: a box to start a chat in it, what its chats should know, and those chats. */
export function ProjectPage({
  project,
  chats,
  mode,
  onMode,
  onCreated,
  onOpen,
  onChange,
  onDelete,
}: {
  project: Project | undefined; // undefined: it was deleted
  chats: Conversation[];
  mode: Mode;
  onMode: (mode: Mode) => void;
  onCreated: (id: string) => void;
  onOpen: (id: string) => void;
  onChange: (change: { name?: string; instructions?: string }) => Promise<void>;
  onDelete: () => void;
}) {
  const [name, setName] = useState<string | null>(null);
  const [instructions, setInstructions] = useState(project?.instructions ?? "");
  const [asking, setAsking] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  if (!project) {
    return (
      <main className="project">
        <p className="dim">This project isn't there anymore.</p>
      </main>
    );
  }
  const save = (change: { name?: string; instructions?: string }) =>
    void onChange(change)
      .then(() => setProblem(null))
      .catch((error: Error) => setProblem(error.message));
  const rename = () => {
    const typed = name?.trim();
    if (typed && typed !== project.name) save({ name: typed });
    setName(null);
  };
  return (
    <main className="project">
      <header>
        <Icon name="folder" size={24} />
        {name === null ? (
          <h1>{project.name}</h1>
        ) : (
          <input
            type="text"
            value={name}
            autoFocus
            maxLength={100}
            aria-label="Project name"
            onChange={(event) => setName(event.target.value)}
            onBlur={rename}
            onKeyDown={(event) => {
              if (event.key === "Enter") rename();
              if (event.key === "Escape") setName(null);
            }}
          />
        )}
        <Menu label="More" align="right" button={<Icon name="more" size={18} />}>
          {(close) => (
            <>
              <button
                type="button"
                className="menu-item"
                onClick={() => {
                  close();
                  setName(project.name);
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
                  setAsking(true);
                }}
              >
                <Icon name="trash" size={16} />
                <span>Delete</span>
              </button>
            </>
          )}
        </Menu>
      </header>
      {problem && <p className="problem">{problem}</p>}
      <Chat
        id={null}
        mode={mode}
        greeting={`New chat in ${project.name}`}
        suggestions={{ chat: [], finance: [] }}
        project={project.id}
        onMode={onMode}
        onCreated={onCreated}
      >
        <div className="project-parts">
          <section>
            <h2>Chats</h2>
            {chats.length ? (
              <ul>
                {chats.map((chat) => (
                  <li key={chat.id}>
                    <button type="button" className="row" onClick={() => onOpen(chat.id)}>
                      <span>{chat.title}</span>
                      <small>{ago(chat.updated_at)}</small>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="dim">None yet. Ask something above, or move a chat here from its menu in the sidebar.</p>
            )}
          </section>
          <div>
            <ProjectFiles project={project.id} />
            <section>
              <h2>Instructions</h2>
              <textarea
                value={instructions}
                rows={6}
                maxLength={8000}
                aria-label="Instructions"
                placeholder="What every chat in this project should know or do. For example: We're looking in Montreal, up to 550,000."
                onChange={(event) => setInstructions(event.target.value)}
                onBlur={() => instructions !== project.instructions && save({ instructions })}
              />
            </section>
          </div>
        </div>
      </Chat>
      {asking && (
        <Confirm
          title="Delete this project?"
          text={
            chats.length
              ? "Its instructions and files go away. Your own copies of the files stay, and its chats move back to your other chats."
              : "Its instructions and files go away. Your own copies of the files stay."
          }
          action="Delete"
          onConfirm={onDelete}
          onClose={() => setAsking(false)}
        />
      )}
    </main>
  );
}
