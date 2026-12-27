#!/usr/bin/env bash
# Stopgap installer for Linux Command Center, until the RPM is published.
#
#   sudo ./packaging/install.sh      install, or update to this checkout
#   sudo ./packaging/uninstall.sh    remove everything this script installed
#
# Installs this checkout into /usr/local (on Bazzite and other Fedora Atomic systems /usr/local
# is writable and survives updates; no reboot needed). The app and its libraries go into a
# root-owned Python environment in /usr/local/lib/linux-command-center, so no ordinary user can
# change the code that asks Polkit for permission. The libraries (PySide6, psutil, jeepney) are
# downloaded from PyPI by pip. Nothing else on the system is changed: no Polkit policy, no
# services, no settings.
set -euo pipefail
umask 022

PREFIX=/usr/local
APP_ID=io.github.jonkellyrice.LinuxCommandCenter
APP_DIR="$PREFIX/lib/linux-command-center"
BIN="$PREFIX/bin/linux-command-center"
DESKTOP="$PREFIX/share/applications/$APP_ID.desktop"
METAINFO="$PREFIX/share/metainfo/$APP_ID.metainfo.xml"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

fail() { echo "install.sh: $*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || fail "run it with sudo: sudo $0"
grep -q '^name = "linux-command-center"$' "$SRC/pyproject.toml" 2>/dev/null \
    || fail "run it from a Linux Command Center checkout ($SRC is not one)"
if command -v rpm >/dev/null && rpm -q linux-command-center >/dev/null 2>&1; then
    fail "the linux-command-center package is installed; use that, or remove it first"
fi
command -v python3 >/dev/null || fail "python3 is missing"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || fail "Python 3.11 or newer is needed"

echo "Installing Linux Command Center from $SRC into $PREFIX"
# Build from a private copy, so nothing is written into the checkout (it belongs to the user).
WORK="$(mktemp -d)"
trap 'rm -rf -- "$WORK"' EXIT
cp -R -- "$SRC/pyproject.toml" "$SRC/README.md" "$SRC/LICENSE" "$SRC/lcc" "$WORK/"
find "$WORK/lcc" -name __pycache__ -prune -exec rm -rf -- {} +

# A fresh environment each time, so an update never mixes old and new files.
rm -rf -- "$APP_DIR"
mkdir -p -- "$APP_DIR"
python3 -m venv -- "$APP_DIR/venv"
"$APP_DIR/venv/bin/python" -m pip install --quiet --disable-pip-version-check --no-cache-dir -- "$WORK"

install -Dm 0644 -- "$SRC/data/$APP_ID.desktop" "$DESKTOP"
install -Dm 0644 -- "$SRC/data/$APP_ID.metainfo.xml" "$METAINFO"
mkdir -p -- "$PREFIX/bin"
ln -sfn -- "$APP_DIR/venv/bin/linux-command-center" "$BIN"
chown -R root:root -- "$APP_DIR"
chmod -R go-w -- "$APP_DIR"
if command -v update-desktop-database >/dev/null; then
    update-desktop-database -q "$PREFIX/share/applications" || true
fi

echo "Done. Open Linux Command Center from the app menu, or run: linux-command-center"
echo "To check that everything works, press Self-Test (or run: linux-command-center --self-test)."
