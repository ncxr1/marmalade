#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Marmalade in its own window; closing the window stops it.
# `./app install` adds it to the app menu and the desktop.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
port=${MARMALADE_PORT:-8000}
url=http://127.0.0.1:$port
log=${XDG_STATE_HOME:-$HOME/.local/state}/marmalade.log
export PATH="$HOME/.local/bin:$PATH"

build() {
  (
    set +eu
    # A click on the desktop doesn't load the shell setup that puts pnpm on the path.
    command -v pnpm >/dev/null || . "${NVM_DIR:-$HOME/.nvm}/nvm.sh"
    cd "$here/frontend" && pnpm install --frozen-lockfile && pnpm build
  )
}

fail() {
  notify-send Marmalade "$1" 2>/dev/null || true
  echo "$1" >&2
  exit 1
}

running() { [[ $(curl -fsS -m 2 "$url/" 2>/dev/null) == *"<title>Marmalade"* ]]; }

stale() {
  cd "$here/frontend"
  [ ! -f dist/index.html ] ||
    [ -n "$(find src index.html package.json vite.config.ts -newer dist/index.html -print -quit)" ]
}

# A browser that can show a page as an app, with a profile of its own.
find_browser() {
  local name id
  for name in google-chrome chromium chromium-browser brave-browser microsoft-edge; do
    if command -v "$name" >/dev/null; then
      browser=("$name")
      profile=${XDG_CONFIG_HOME:-$HOME/.config}/marmalade-window
      return
    fi
  done
  for id in com.google.Chrome org.chromium.Chromium com.brave.Browser com.microsoft.Edge; do
    if flatpak info "$id" >/dev/null 2>&1; then
      browser=(flatpak run "$id")
      profile=$HOME/.var/app/$id/config/marmalade-window
      return
    fi
  done
  return 1
}

if [ "${1:-}" = install ]; then
  build
  entry=${XDG_DATA_HOME:-$HOME/.local/share}/applications/marmalade.desktop
  desktop=$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")
  mkdir -p "$(dirname "$entry")" "$desktop"
  # A shortcut that was already there is kept under another name.
  [ ! -f "$entry" ] || grep -qF "$here/app" "$entry" || mv "$entry" "$entry.bak-$(date +%Y%m%d-%H%M%S)"
  printf '%s\n' '[Desktop Entry]' Type=Application Name=Marmalade 'Comment=Chat and money assistant' \
    "Exec=\"$here/app\"" "Icon=$here/assets/logo.svg" Terminal=false 'Categories=Office;Finance;' \
    StartupWMClass=Marmalade >"$entry"
  chmod +x "$entry"
  ln -sf "$entry" "$desktop/marmalade.desktop"
  echo "Marmalade is in your app menu and on your desktop."
  exit
fi

mkdir -p "$(dirname "$log")"
server=
exec 9>"$log.lock"
flock 9 # two quick clicks start one server
if ! running; then
  : >"$log"
  if (stale); then
    build >>"$log" 2>&1 || fail "Marmalade couldn't be built. See $log"
  fi
  (cd "$here/backend" && exec uv run uvicorn marmalade.main:app --host 127.0.0.1 --port "$port") \
    >>"$log" 2>&1 9>&- &
  server=$!
  trap 'kill "$server" 2>/dev/null; wait "$server" 2>/dev/null || true' EXIT
  until running; do
    kill -0 "$server" 2>/dev/null || fail "Marmalade couldn't start. See $log"
    sleep 0.2
  done
fi
flock -u 9

if find_browser; then
  "${browser[@]}" --app="$url" --class=Marmalade --user-data-dir="$profile" \
    --no-first-run --no-default-browser-check >>"$log" 2>&1 9>&- || true
  # A second click hands its window to the first browser, so wait for the last window to close.
  while [ -n "$server" ] && pgrep -f -- "--user-data-dir=$profile" >/dev/null; do sleep 1; done
else
  xdg-open "$url"
  [ -z "$server" ] || wait "$server"
fi
