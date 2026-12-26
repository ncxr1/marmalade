// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useMemo, useState } from "react";

import {
  changeConversation,
  changeProject,
  changeSettings,
  createProject,
  deleteConversation,
  deleteProject,
  getEngine,
  getMoney,
  getSettings,
  listConversations,
  listProjects,
} from "./api";
import type { Conversation, Engine, Everything, Mode, MoneyOverview, Project, Settings } from "./api";
import { Chat } from "./Chat";
import { Icon } from "./icons";
import { ModelMenu } from "./ModelMenu";
import { MoneyPage } from "./MoneyPage";
import { PortfolioPage } from "./PortfolioPage";
import { Hidden } from "./privacy";
import { ProjectPage } from "./ProjectPage";
import { useRoute } from "./route";
import type { Route } from "./route";
import { SettingsContext } from "./settingsContext";
import type { Section, SettingsStore } from "./settingsContext";
import { SettingsDialog } from "./SettingsDialog";
import { Sidebar } from "./Sidebar";
import { forget, onChatChanged } from "./threads";
import { IconButton, Tips } from "./ui";

const SUGGESTIONS: Record<Mode, string[]> = {
  chat: ["Explain how index funds work", "Help me write a difficult email", "Give me a simple dinner idea"],
  finance: ["How is this month going?", "What did I spend on food last month?", "How are my investments doing?"],
};

const narrow = () => window.matchMedia("(max-width: 900px)").matches;

function useSettingsStore(open: (section: Section) => void): SettingsStore {
  const [all, setAll] = useState<Everything | null>(null);
  const [engine, setEngine] = useState<Engine | null>(null);
  const [error, setError] = useState<string | null>(null);

  const take = useCallback((found: Everything) => {
    setAll(found);
    setEngine(found.engine);
    setError(null);
  }, []);
  const refresh = useCallback(
    () => getSettings().then(take).catch((caught: Error) => setError(caught.message)),
    [take],
  );
  const change = useCallback(
    async (patch: Partial<Settings>) => {
      // Show the choice at once; the answer brings what else it changed.
      setAll((now) => now && { ...now, settings: { ...now.settings, ...patch } });
      try {
        take(await changeSettings(patch));
      } catch (caught) {
        await refresh();
        setError((caught as Error).message);
      }
    },
    [refresh, take],
  );

  useEffect(() => void refresh(), [refresh]);
  // Coming back to the window, say from adding a model file, shows what changed.
  useEffect(() => {
    const back = () => void refresh();
    window.addEventListener("focus", back);
    return () => window.removeEventListener("focus", back);
  }, [refresh]);
  // Keep an eye on the engine while someone is looking, closer while a model loads.
  const loading = engine?.state === "loading";
  useEffect(() => {
    const timer = setInterval(
      () => {
        if (document.hidden) return;
        getEngine()
          .then((found) => {
            setEngine((now) => {
              if (now && now.state !== found.state) void refresh();
              return found;
            });
          })
          .catch(() => undefined);
      },
      loading ? 1000 : 5000,
    );
    return () => clearInterval(timer);
  }, [loading, refresh]);

  return useMemo(
    () => ({ all, engine, error, change, refresh, open }),
    [all, engine, error, change, refresh, open],
  );
}

export function App() {
  const [route, setRoute] = useRoute();
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [section, setSection] = useState<Section | null>(null);
  const [sidebar, setSidebar] = useState(() => !narrow());
  const [assistant, setAssistant] = useState(() => !narrow());
  const [newMode, setNewMode] = useState<Mode | null>(null);
  const [money, setMoney] = useState<MoneyOverview | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const store = useSettingsStore(setSection);
  const settings = store.all?.settings;

  const refreshChats = useCallback(
    () => listConversations().then(setConversations).catch((error: Error) => setProblem(error.message)),
    [],
  );
  const refreshProjects = useCallback(
    () => listProjects().then(setProjects).catch((error: Error) => setProblem(error.message)),
    [],
  );
  const refreshMoney = useCallback(
    () =>
      getMoney()
        .then((found) => {
          setMoney(found);
          setProblem(null);
        })
        .catch((error: Error) => setProblem(error.message)),
    [],
  );
  // The settings window shows the bank connection.
  const settingsOpen = section !== null;
  useEffect(() => {
    if (settingsOpen) void refreshMoney();
  }, [settingsOpen, refreshMoney]);
  const moneyChanged = useCallback(() => {
    void refreshMoney();
    void store.refresh();
  }, [refreshMoney, store]);

  useEffect(() => {
    void refreshChats();
    void refreshProjects();
    onChatChanged(() => void refreshChats());
  }, [refreshChats, refreshProjects]);
  // The daily sync may have run since the page was last open, and prices may have moved.
  const market = settings?.market_data;
  useEffect(() => {
    if (route.page === "money") void refreshMoney();
  }, [route.page, market, refreshMoney]);

  useEffect(() => {
    if (!settings) return;
    const root = document.documentElement;
    if (settings.theme === "system") delete root.dataset.theme;
    else root.dataset.theme = settings.theme;
    localStorage.setItem("theme", settings.theme); // so that the next start has no flash
  }, [settings]);

  const go = (to: Route) => {
    if (to.page === "chat" && !to.id) setNewMode(null);
    setRoute(to);
    if (narrow()) setSidebar(false);
  };

  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey)) return;
      if (event.shiftKey && event.key.toLowerCase() === "o") {
        event.preventDefault();
        setNewMode(null);
        setRoute({ page: "chat", id: null });
      } else if (event.key === ",") {
        event.preventDefault();
        setSection("general");
      }
    };
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [setRoute]);

  const open = route.page === "chat" ? conversations.find((c) => c.id === route.id) : undefined;
  const project = projects?.find((p) => p.id === (route.page === "project" ? route.id : open?.project_id));
  const mode = open?.mode ?? newMode ?? settings?.default_mode ?? "chat";
  const created = (id: string) => {
    void refreshChats();
    setRoute({ page: "chat", id });
  };
  const pageProps = {
    conversations,
    assistant,
    onAssistant: setAssistant,
    onChatCreated: () => void refreshChats(),
    onExpand: (id: string) => setRoute({ page: "chat", id }),
  };

  return (
    <SettingsContext value={store}>
      <Hidden value={settings?.hide_amounts ?? false}>
        <div className={`app ${sidebar ? "" : "no-sidebar"}`}>
          {sidebar && (
            <>
              <Sidebar
                conversations={conversations}
                projects={projects ?? []}
                route={route}
                onRoute={go}
                onHide={() => setSidebar(false)}
                onSettings={() => setSection("general")}
                onRename={(id, title) => void changeConversation(id, { title }).then(refreshChats)}
                onMove={(id, project_id) => void changeConversation(id, { project_id }).then(refreshChats)}
                onNewProject={async (name) => {
                  const made = await createProject(name);
                  await refreshProjects();
                  go({ page: "project", id: made.id });
                }}
                onDelete={(id) =>
                  void deleteConversation(id).then(() => {
                    forget(id);
                    if (route.page === "chat" && route.id === id) go({ page: "chat", id: null });
                    void refreshChats();
                  })
                }
              />
              <button type="button" className="shade" aria-label="Hide sidebar" onClick={() => setSidebar(false)} />
            </>
          )}
          <div className="content">
            {!sidebar && (
              <IconButton icon="sidebar" label="Show sidebar" className="show-sidebar" onClick={() => setSidebar(true)} />
            )}
            {route.page === "chat" && (
              <>
                <header className="topbar">
                  <ModelMenu />
                  {project && (
                    <button type="button" className="in-project" onClick={() => go({ page: "project", id: project.id })}>
                      <Icon name="folder" size={16} />
                      <span>{project.name}</span>
                    </button>
                  )}
                </header>
                <Chat
                  key={route.id ?? "new"}
                  id={route.id}
                  mode={mode}
                  greeting={mode === "finance" ? "What do you want to know about your money?" : "How can I help?"}
                  suggestions={SUGGESTIONS}
                  onMode={(next) => {
                    if (!route.id) setNewMode(next);
                    else setConversations((now) => now.map((c) => (c.id === route.id ? { ...c, mode: next } : c)));
                  }}
                  onCreated={created}
                />
              </>
            )}
            {route.page === "project" && projects && (
              <ProjectPage
                key={route.id}
                project={project}
                chats={conversations.filter((chat) => chat.project_id === route.id)}
                mode={mode}
                onMode={setNewMode}
                onCreated={created}
                onOpen={(id) => go({ page: "chat", id })}
                onChange={async (change) => {
                  await changeProject(route.id, change);
                  await refreshProjects();
                }}
                onDelete={() =>
                  void deleteProject(route.id).then(() => {
                    go({ page: "chat", id: null });
                    void refreshProjects();
                    void refreshChats();
                  })
                }
              />
            )}
            {route.page === "money" && (
              <MoneyPage data={money} problem={problem} onChanged={moneyChanged} {...pageProps} />
            )}
            {route.page === "portfolio" && (
              <PortfolioPage onMoney={() => go({ page: "money" })} onChanged={moneyChanged} {...pageProps} />
            )}
          </div>
          {section && (
            <SettingsDialog
              section={section}
              onSection={setSection}
              onClose={() => setSection(null)}
              connection={money?.connection ?? null}
              onMoney={() => {
                setSection(null);
                go({ page: "money" });
              }}
              onMoneyChanged={moneyChanged}
            />
          )}
          <Tips />
        </div>
      </Hidden>
    </SettingsContext>
  );
}
