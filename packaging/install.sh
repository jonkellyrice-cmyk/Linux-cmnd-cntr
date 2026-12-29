#!/usr/bin/env bash
# Stopgap installer for Linux Command Center, until the RPM is published.
#
#   sudo ./packaging/install.sh      install, or update to this checkout
#   sudo ./packaging/uninstall.sh    remove everything this script installed
#
# Installs this checkout into /usr/local (on Bazzite and other Fedora Atomic systems /usr/local
# is writable and survives updates; no reboot needed). The app and its libraries go into a
# root-owned Python environment in /usr/local/lib/linux-command-center, so no ordinary user can
# change the code that asks Polkit for permission. The libraries are the exact, hash-checked
# wheels listed in packaging/requirements.lock, downloaded from PyPI; nothing is built from
# source except this app. Nothing else on the system is changed: no Polkit policy, no services,
# no settings. After a system upgrade that changes Python's version, run it again.
set -euo pipefail
umask 022

PREFIX=/usr/local
APP_ID=io.github.jonkellyrice.LinuxCommandCenter
APP_DIR="$PREFIX/lib/linux-command-center"
NEW_DIR="$APP_DIR.new"
OLD_DIR="$APP_DIR.old"
BIN="$PREFIX/bin/linux-command-center"
DESKTOP="$PREFIX/share/applications/$APP_ID.desktop"
METAINFO="$PREFIX/share/metainfo/$APP_ID.metainfo.xml"
MARK="# linux-command-center stopgap launcher"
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
if [ -e "$BIN" ] || [ -L "$BIN" ]; then
    grep -qxF "$MARK" "$BIN" 2>/dev/null || fail "$BIN exists and was not installed by this script"
fi

echo "Installing Linux Command Center from $SRC into $PREFIX"
WORK="$(mktemp -d)"
trap 'rm -rf -- "$WORK" "$NEW_DIR"' EXIT

# Build from a private, root-owned copy, so nothing is written into the checkout (it belongs to
# the user) and nothing in it can change while it is read.
mkdir -- "$WORK/src" "$WORK/src/packaging"
cp -R -- "$SRC/pyproject.toml" "$SRC/README.md" "$SRC/LICENSE" "$SRC/lcc" "$WORK/src/"
cp -- "$SRC/packaging/requirements.lock" "$WORK/src/packaging/"
# A symbolic link (or a device or pipe) in the copy could make this root build read a file the
# checkout's owner cannot, and install it readable by everyone. Refuse them all.
if [ -n "$(find "$WORK/src" ! -type f ! -type d -print -quit)" ]; then
    fail "the checkout contains symbolic links or special files; refusing to install from it"
fi
find "$WORK/src/lcc" -name __pycache__ -prune -exec rm -rf -- {} +

# Build the new copy beside the old one, then swap, so a failed download leaves the old one working.
rm -rf -- "$NEW_DIR"
mkdir -- "$NEW_DIR"
python3 -m venv -- "$NEW_DIR/venv"
PIP=("$NEW_DIR/venv/bin/python" -m pip --isolated --disable-pip-version-check --no-cache-dir --quiet)
"${PIP[@]}" install --require-hashes --only-binary=:all: -r "$WORK/src/packaging/requirements.lock"
"${PIP[@]}" install --no-deps --no-build-isolation --no-index -- "$WORK/src"
# Where this was installed from, so the app's "Terminal Commands" can fill in the repository
# folder for the update command (the person still chooses to run it).
case "$SRC" in *$'\n'*) ;; *) printf '%s\n' "$SRC" > "$NEW_DIR/source-folder" ;; esac
chown -R root:root -- "$NEW_DIR"
chmod -R go-w -- "$NEW_DIR"

# The launcher runs the app with this environment's Python and says plainly when a system
# upgrade has changed Python's version under it.
cat > "$WORK/launcher" <<LAUNCHER
#!/bin/sh
$MARK
PY="$APP_DIR/venv/bin/python"
if ! "\$PY" -c 'import lcc' 2>/dev/null; then
    echo "Linux Command Center cannot start: the system's Python changed since it was installed." >&2
    echo "Install it again from the repository folder: sudo ./packaging/install.sh" >&2
    exit 1
fi
cd / || exit 1  # never load an "lcc" folder from wherever the command was typed
exec "\$PY" -P -m lcc "\$@"
LAUNCHER

rm -rf -- "$OLD_DIR"
if [ -d "$APP_DIR" ]; then mv -- "$APP_DIR" "$OLD_DIR"; fi
mv -- "$NEW_DIR" "$APP_DIR"
rm -rf -- "$OLD_DIR"

mkdir -p -- "$PREFIX/bin"
rm -f -- "$BIN"
install -m 0755 -- "$WORK/launcher" "$BIN"
install -Dm 0644 -- "$SRC/data/$APP_ID.desktop" "$DESKTOP"
install -Dm 0644 -- "$SRC/data/$APP_ID.metainfo.xml" "$METAINFO"
if command -v update-desktop-database >/dev/null; then
    update-desktop-database -q "$PREFIX/share/applications" || true
fi

echo "Done. Open Linux Command Center from the app menu, or run: linux-command-center"
echo "To check that everything works, press Self-Test (or run: linux-command-center --self-test)."
