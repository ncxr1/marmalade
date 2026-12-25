// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import type { Conversation, Place } from "./api";
import { Chat } from "./Chat";
import { ModelMenu } from "./ModelMenu";
import { IconButton } from "./ui";

/** The assistant beside a page. It keeps that page's latest conversation. */
export function Assistant({
  place,
  conversations,
  greeting,
  suggestions,
  onCreated,
  onExpand,
  onClose,
}: {
  place: Exclude<Place, "">;
  conversations: Conversation[];
  greeting: string;
  suggestions: string[];
  onCreated: () => void;
  onExpand: (id: string) => void;
  onClose: () => void;
}) {
  // undefined: the page's latest one, null: a new one
  const [chosen, setChosen] = useState<string | null | undefined>(undefined);
  const latest = conversations.find((c) => c.place === place)?.id ?? null;
  const gone = chosen && !conversations.some((c) => c.id === chosen) && latest !== null;
  const id = chosen === undefined || gone ? latest : chosen;
  return (
    <aside className="side-chat" aria-label="Assistant">
      <header>
        <ModelMenu />
        {id && (
          <>
            <IconButton icon="edit" label="New conversation" onClick={() => setChosen(null)} />
            <IconButton icon="chat" label="Open as a full chat" onClick={() => onExpand(id)} />
          </>
        )}
        <IconButton icon="close" label="Hide assistant" onClick={onClose} />
      </header>
      <Chat
        key={id ?? "new"}
        id={id}
        mode="finance"
        place={place}
        greeting={greeting}
        suggestions={{ chat: suggestions, finance: suggestions }}
        onCreated={(created) => {
          setChosen(created);
          onCreated();
        }}
      />
    </aside>
  );
}
