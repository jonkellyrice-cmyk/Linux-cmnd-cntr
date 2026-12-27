#!/usr/bin/env bash
# Removes what packaging/install.sh installed, and nothing else. Your settings and reports in
# ~/.config/linux-command-center and ~/.local/state/linux-command-center are kept.
set -euo pipefail

PREFIX=/usr/local
APP_ID=io.github.jonkellyrice.LinuxCommandCenter
APP_DIR="$PREFIX/lib/linux-command-center"
BIN="$PREFIX/bin/linux-command-center"
MARK="# linux-command-center stopgap launcher"

[ "$(id -u)" -eq 0 ] || { echo "uninstall.sh: run it with sudo: sudo $0" >&2; exit 1; }

if [ -e "$BIN" ] || [ -L "$BIN" ]; then
    if grep -qxF "$MARK" "$BIN" 2>/dev/null; then
        rm -f -- "$BIN"
    else
        echo "uninstall.sh: kept $BIN: it was not installed by install.sh" >&2
    fi
fi
rm -f -- "$PREFIX/share/applications/$APP_ID.desktop" \
         "$PREFIX/share/metainfo/$APP_ID.metainfo.xml"
rm -rf -- "$APP_DIR" "$APP_DIR.new" "$APP_DIR.old"
if command -v update-desktop-database >/dev/null; then
    update-desktop-database -q "$PREFIX/share/applications" || true
fi
echo "Linux Command Center is removed. Your settings and reports were kept."
