// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useState } from "react";

import {
  createConversation,
  deleteConversation,
  getEngine,
  listConversations,
  renameConversation,
} from "./api";
import type { Conversation, EngineStatus } from "./api";
import { ChatView } from "./ChatView";
import { SettingsPage } from "./SettingsPage";
import type { Section } from "./settingsSections";
import { Sidebar } from "./Sidebar";

export function App() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [engine, setEngine] = useState<EngineStatus>({
    online: false,
    model: null,
    state: "stopped",
    error: null,
  });
  const [page, setPage] = useState<"chat" | "settings">("chat");
  const [section, setSection] = useState<Section>("general");

  const refresh = useCallback(async () => {
    setConversations(await listConversations());
  }, []);

  const startNew = useCallback(async () => {
    const created = await createConversation();
    await refresh();
    setActiveId(created.id);
    setPage("chat");
  }, [refresh]);

  useEffect(() => {
    void (async () => {
      const existing = await listConversations();
      setConversations(existing);
      if (existing.length > 0) setActiveId(existing[0].id);
      else await startNew();
    })();
  }, [startNew]);

  const checkEngine = useCallback(() => void getEngine().then(setEngine), []);

  useEffect(() => {
    checkEngine();
    // Look more often while a model is loading.
    const timer = setInterval(checkEngine, engine.state === "loading" ? 1000 : 5000);
    return () => clearInterval(timer);
  }, [checkEngine, engine.state]);

  async function remove(id: string) {
    await deleteConversation(id);
    const remaining = await listConversations();
    setConversations(remaining);
    if (id === activeId) {
      if (remaining.length > 0) setActiveId(remaining[0].id);
      else await startNew();
    }
  }

  return (
    <div className="app">
      <Sidebar
        conversations={conversations}
        activeId={activeId}
        settingsOpen={page === "settings"}
        onSettings={() => setPage("settings")}
        onSelect={(id) => {
          setActiveId(id);
          setPage("chat");
        }}
        onNew={() => void startNew()}
        onRename={(id, title) => void renameConversation(id, title).then(refresh)}
        onDelete={(id) => void remove(id)}
      />
      {page === "settings" && (
        <SettingsPage
          section={section}
          onSection={setSection}
          engine={engine}
          onEngineChanged={checkEngine}
        />
      )}
      {page === "chat" && activeId && (
        <ChatView
          key={activeId}
          conversationId={activeId}
          engine={engine}
          title={conversations.find((c) => c.id === activeId)?.title ?? "New chat"}
          onChanged={() => void refresh()}
          onEngineChanged={checkEngine}
          onSettings={() => {
            setSection("llama.cpp");
            setPage("settings");
          }}
        />
      )}
    </div>
  );
}
