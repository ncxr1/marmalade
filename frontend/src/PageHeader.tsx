// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from "react";

import { useSettings } from "./settingsContext";
import { IconButton } from "./ui";

/** The top of the Money and Portfolio pages, with the switches both of them have. */
export function PageHeader({
  title,
  children,
  assistant,
  onAssistant,
}: {
  title: string;
  children?: ReactNode;
  assistant: boolean;
  onAssistant: () => void;
}) {
  const { all, change } = useSettings();
  const hidden = all?.settings.hide_amounts ?? false;
  return (
    <header className="page-header">
      <h1>{title}</h1>
      <div>
        {children}
        <IconButton
          icon={hidden ? "eyeOff" : "eye"}
          label={hidden ? "Show amounts" : "Hide amounts"}
          onClick={() => void change({ hide_amounts: !hidden })}
        />
        <button type="button" className="button ask" aria-pressed={assistant} onClick={onAssistant}>
          Assistant
        </button>
      </div>
    </header>
  );
}
