#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Opens Marmalade. Closing the window stops it.
# `./app install` adds it to the app menu and the desktop.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
native=$here/native
log=${XDG_STATE_HOME:-$HOME/.local/state}/marmalade-build.log

# Does nothing when nothing changed.
build() {
  if [ -x "$native/build/marmalade" ] && [ -z "$(find "$native" "$here/assets" -path "$native/build" -prune -o -newer "$native/build/marmalade" -print -quit)" ]; then
    return
  fi
  cmake -S "$native" -B "$native/build" -G Ninja && cmake --build "$native/build" --target marmalade && touch "$native/build/marmalade"
}

if [ "${1:-}" = install ]; then
  build
  entry=${XDG_DATA_HOME:-$HOME/.local/share}/applications/marmalade.desktop
  desktop=$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")
  mkdir -p "$(dirname "$entry")" "$desktop"
  # A shortcut that was already there is kept under another name.
  [ ! -f "$entry" ] || grep -qF "$here/app" "$entry" || mv "$entry" "$entry.bak-$(date +%Y%m%d-%H%M%S)"
  printf '%s\n' '[Desktop Entry]' Type=Application Name=Marmalade 'Comment=AI chat, money and investing' \
    "Exec=\"$here/app\"" "Icon=$here/assets/logo.svg" Terminal=false 'Categories=Office;Finance;' \
    StartupWMClass=Marmalade >"$entry"
  chmod +x "$entry"
  ln -sf "$entry" "$desktop/marmalade.desktop"
  echo "Marmalade is in your app menu and on your desktop."
  exit
fi

mkdir -p "$(dirname "$log")"
exec 9>"$log.lock"
flock 9 # two quick clicks build once
if ! build >"$log" 2>&1; then
  notify-send Marmalade "Marmalade couldn't be built. See $log" 2>/dev/null || true
  echo "Marmalade couldn't be built. See $log" >&2
  exit 1
fi
exec "$native/build/marmalade" 9>&-
