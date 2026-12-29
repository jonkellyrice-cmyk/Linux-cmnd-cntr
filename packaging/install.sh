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

# One install at a time (two app windows, or the app and a terminal): they share the folders below.
LOCK=/run/lock/linux-command-center-install
[ -d /run/lock ] || LOCK=/run/linux-command-center-install
exec 9>"$LOCK"
flock -n 9 || fail "another installation is running; try again when it has finished"

echo "Installing Linux Command Center from $SRC into $PREFIX"
WORK="$(mktemp -d)"
trap 'rm -rf -- "$WORK" "$NEW_DIR"' EXIT

# Build from a private, root-owned copy, so nothing is written into the checkout (it belongs to
# the user) and nothing in it can change while it is read.
mkdir -- "$WORK/src" "$WORK/src/packaging" "$WORK/src/data"
cp -R -- "$SRC/pyproject.toml" "$SRC/README.md" "$SRC/LICENSE" "$SRC/lcc" "$WORK/src/"
cp -- "$SRC/data/$APP_ID.desktop" "$SRC/data/$APP_ID.metainfo.xml" "$WORK/src/data/"
cp -- "$SRC/packaging/requirements.lock" "$SRC/packaging/update-helper" "$WORK/src/packaging/"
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
# "Update Linux Command Center" runs this helper through pkexec (see the helper for what it does).
install -m 0755 -- "$WORK/src/packaging/update-helper" "$NEW_DIR/update-helper"
# Which commit this is, so the app can tell whether a newer one exists. The updater passes it;
# otherwise it is read from the checkout's .git files (as plain files: no git runs as root on
# the user's checkout). Only a 40-character commit ID is ever written.
COMMIT="${LCC_SOURCE_COMMIT:-}"
# Each file must really be inside the checkout's own .git folder: no symbolic link may lead out.
GIT_DIR_REAL=""
if [ -d "$SRC/.git" ] && [ ! -L "$SRC/.git" ]; then GIT_DIR_REAL="$(realpath -e -- "$SRC/.git")"; fi
in_git() { local real; real="$(realpath -e -- "$1" 2>/dev/null)" && [ ! -L "$1" ] && [ -f "$real" ] \
    && [ -n "$GIT_DIR_REAL" ] && [[ "$real" == "$GIT_DIR_REAL"/* ]]; }
if [ -z "$COMMIT" ] && in_git "$SRC/.git/HEAD"; then
    HEAD_LINE="$(head -c 200 -- "$SRC/.git/HEAD" | head -n 1)"
    case "$HEAD_LINE" in
        "ref: refs/heads/"*)
            REF="${HEAD_LINE#ref: }"
            case "$REF" in *..*) REF="" ;; esac
            if [ -n "$REF" ] && in_git "$SRC/.git/$REF"; then
                COMMIT="$(head -c 40 -- "$SRC/.git/$REF")"
            elif [ -n "$REF" ] && in_git "$SRC/.git/packed-refs"; then
                COMMIT="$(grep -m 1 -F " $REF" -- "$SRC/.git/packed-refs" | awk -v r="$REF" '$2 == r { print $1 }')" || true
            fi ;;
        *) COMMIT="$HEAD_LINE" ;;
    esac
fi
if [[ "$COMMIT" =~ ^[0-9a-f]{40}$ ]]; then
    echo "$COMMIT" > "$NEW_DIR/source-commit"
fi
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
cd / || exit 1
exec "\$PY" -P -m lcc "\$@"
LAUNCHER

rm -rf -- "$OLD_DIR"
if [ -d "$APP_DIR" ]; then mv -- "$APP_DIR" "$OLD_DIR"; fi
mv -- "$NEW_DIR" "$APP_DIR"
# From here the new copy is in place: a failure says so (exit 5), never "nothing changed".
trap 'echo "install.sh: the new version is installed, but this step failed" >&2; exit 5' ERR
rm -rf -- "$OLD_DIR"

mkdir -p -- "$PREFIX/bin"
install -m 0755 -- "$WORK/launcher" "$BIN.new"
mv -f -- "$BIN.new" "$BIN"  # replaced in one step, so there is always a launcher
install -Dm 0644 -- "$WORK/src/data/$APP_ID.desktop" "$DESKTOP"
install -Dm 0644 -- "$WORK/src/data/$APP_ID.metainfo.xml" "$METAINFO"
if command -v update-desktop-database >/dev/null; then
    update-desktop-database -q "$PREFIX/share/applications" || true
fi

echo "Done. Open Linux Command Center from the app menu, or run: linux-command-center"
echo "To check that everything works, press Self-Test (or run: linux-command-center --self-test)."
