#!/usr/bin/env bash
# Builds and installs the home-made apps in apps/ (for example Desk Clock) as Flatpaks, for your
# user only. Run it as yourself, not with sudo:
#
#   ./packaging/build-apps.sh
#
# The "Update Linux Command Center" command in the app runs it after the installer.
#
# What it uses: flatpak (part of Bazzite), flatpak-builder (installed from Flathub as the
# org.flatpak.Builder app, for your user), and KDE's runtime and build kit from Flathub, which the
# first build downloads (about 1-2 GB, once). Nothing system-wide is changed and no password is
# needed. An app whose files have not changed since its last build is skipped.
#
# An app folder may hold kwin-rule.ini: a KDE window rule (for example "always on top, remember
# where it was") added to ~/.config/kwinrulesrc the first time. After that it is left alone, so
# changes made in System Settings -> Window Management -> Window Rules stay.
set -uo pipefail
umask 022

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE="${XDG_CACHE_HOME:-$HOME/.cache}/linux-command-center/apps"
FLATHUB=https://dl.flathub.org/repo/flathub.flatpakrepo
BUILDER=org.flatpak.Builder

fail() { echo "build-apps.sh: $*" >&2; exit 1; }
say() { printf '\n== %s\n' "$*"; }

[ "$(id -u)" -ne 0 ] || fail "run it as yourself, without sudo: the apps are installed for your user"
[ -d "$SRC/apps" ] || fail "run it from a Linux Command Center checkout ($SRC/apps is missing)"
command -v flatpak >/dev/null || fail "flatpak is missing"

# The folders of the apps to build: every apps/<name>/ with a Flatpak recipe named after its app id.
app_manifests() {
    local m
    for m in "$SRC"/apps/*/*.yml; do
        [ -f "$m" ] || continue
        case "$(basename "$(dirname "$m")")" in common) continue ;; esac
        printf '%s\n' "$m"
    done
}

# A fingerprint of everything an app is built from: its own folder and the shared apps/common.
fingerprint() {
    (cd "$SRC/apps" && find "$1" common -type f ! -name '*.pyc' -print0 | LC_ALL=C sort -z \
        | xargs -0 sha256sum) | sha256sum | cut -d' ' -f1
}

installed() { flatpak info --user "$1" >/dev/null 2>&1; }

ensure_builder() {
    flatpak remote-add --user --if-not-exists flathub "$FLATHUB" || fail "could not add Flathub"
    if ! installed "$BUILDER"; then
        say "Installing flatpak-builder (from Flathub, for your user)"
        flatpak install --user --noninteractive -y flathub "$BUILDER" || fail "could not install $BUILDER"
    fi
}

# Adds the app's KDE window rule the first time. Values come from kwin-rule.ini (key=value lines).
add_window_rule() {
    local id="$1" ini="$2" rules count key value
    [ -f "$ini" ] || return 0
    if ! command -v kwriteconfig6 >/dev/null || ! command -v kreadconfig6 >/dev/null; then
        echo "   (KDE's config tools are missing; skipped the window rule)"
        return 0
    fi
    rules="$(kreadconfig6 --file kwinrulesrc --group General --key rules)"
    case ",$rules," in *",$id,"*) return 0 ;; esac  # already there: keep any changes you made
    while IFS='=' read -r key value; do
        case "$key" in ''|'#'*) continue ;; esac
        kwriteconfig6 --file kwinrulesrc --group "$id" --key "$key" "$value"
    done < "$ini"
    rules="${rules:+$rules,}$id"
    count="$(printf '%s' "$rules" | tr ',' '\n' | grep -c .)"
    kwriteconfig6 --file kwinrulesrc --group General --key rules "$rules"
    kwriteconfig6 --file kwinrulesrc --group General --key count "$count"
    dbus-send --session --type=method_call --dest=org.kde.KWin /KWin org.kde.KWin.reconfigure >/dev/null 2>&1 || true
    echo "   Added its KDE window rule (System Settings -> Window Management -> Window Rules)."
}

build_one() {
    local manifest="$1" dir id name stamp print
    dir="$(dirname "$manifest")"
    name="$(basename "$dir")"
    id="$(basename "$manifest" .yml)"
    stamp="$STATE/$id.fingerprint"
    print="$(fingerprint "$name")"
    if installed "$id" && [ -f "$stamp" ] && [ "$(cat "$stamp")" = "$print" ]; then
        echo "   $id is up to date."
        add_window_rule "$id" "$dir/kwin-rule.ini"
        return 0
    fi
    say "Building $id (the first build downloads KDE's build kit: about 1-2 GB, once)"
    local extra=()
    # flatpak-builder caches through FUSE; where that is not usable (some containers), build without it.
    [ -r /dev/fuse ] && [ -w /dev/fuse ] || extra=(--disable-rofiles-fuse)
    if flatpak run "$BUILDER" --user --install --install-deps-from=flathub --force-clean --ccache "${extra[@]}" \
            --state-dir="$STATE/flatpak-builder" "$STATE/build/$id" "$manifest"; then
        printf '%s\n' "$print" > "$stamp"
        add_window_rule "$id" "$dir/kwin-rule.ini"
        echo "   Installed $id. Open it from My Apps in Linux Command Center, or from the app menu."
        return 0
    fi
    echo "   Building $id failed (see above). The version you had, if any, is unchanged." >&2
    return 1
}

mkdir -p "$STATE" || fail "cannot create $STATE"
mapfile -t manifests < <(app_manifests)
[ "${#manifests[@]}" -gt 0 ] || { echo "No apps to build."; exit 0; }

say "Home-made apps: ${#manifests[@]}"
ensure_builder
failed=0
for manifest in "${manifests[@]}"; do
    build_one "$manifest" || failed=$((failed + 1))
done
if [ "$failed" -gt 0 ]; then
    fail "$failed app(s) failed to build"
fi
say "All apps are built and installed."
