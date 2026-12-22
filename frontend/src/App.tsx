// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useState } from "react";

import {
  createConversation,
  deleteConversation,
  isEngineOnline,
  listConversations,
  renameConversation,
} from "./api";
import type { Conversation } from "./api";
import { ChatView } from "./ChatView";
import { SettingsPage } from "./SettingsPage";
import { Sidebar } from "./Sidebar";

export function App() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [engineOnline, setEngineOnline] = useState(false);
  const [page, setPage] = useState<"chat" | "settings">("chat");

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

  useEffect(() => {
    const check = () => void isEngineOnline().then(setEngineOnline);
    check();
    const timer = setInterval(check, 5000);
    return () => clearInterval(timer);
  }, []);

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
        activeId={page === "chat" ? activeId : null}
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
      {page === "settings" && <SettingsPage engineOnline={engineOnline} />}
      {page === "chat" && activeId && (
        <ChatView
          key={activeId}
          conversationId={activeId}
          engineOnline={engineOnline}
          title={conversations.find((c) => c.id === activeId)?.title ?? "New chat"}
          onChanged={() => void refresh()}
        />
      )}
    </div>
  );
}
