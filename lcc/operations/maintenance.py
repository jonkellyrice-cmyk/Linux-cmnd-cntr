"""Maintenance (Phase 3): app installs, removals and updates, system update and rollback,
and a cache clean-up. Low and moderate risk only.

How these are authorised: the app never runs as root and never handles a password. It
runs the normal `flatpak` and `rpm-ostree` programs as the user; they ask their own
system services (flatpak's system helper, rpm-ostreed) over D-Bus, and those services
ask Polkit, which shows the desktop's own permission prompt when one is needed.
`flatpak` is run with `-y` but never `--noninteractive`: that flag would also stop
Polkit from asking, so a system-wide change could only fail.

Every moderate operation has a read-only preview and a fingerprint of the state it
acts on; the service refuses to run it without a fresh confirmation (lcc.core.service).
"""
from __future__ import annotations

import json

from lcc.core.model import Effect, KeyValue, Result, RiskLevel, Status, Table
from lcc.core.params import FLATPAK_APP_ID, Choice, Identifier, ParamError, ParamSchema
from lcc.core.registry import Category, Operation, Registry, Reversibility
from lcc.operations._common import run_program
from lcc.operations.software import _tsv, parse_flatpak_info
from lcc.operations.system import RPM_OSTREE_ARGS, _image, image_only

REMOTE = "flathub"  # the only remote the app installs from
SCOPES = {"All users": "--system", "Just me": "--user"}
INSTALLATION_NAMES = {"system": "All users", "user": "Just me"}

INSTALLED_ARGS = ("list", "--app", "--columns=application,installation,active")
UPDATES_PREVIEW_ARGS = ("remote-ls", "--updates", "--columns=name,application,version,branch")
UPDATES_FINGERPRINT_ARGS = ("remote-ls", "--updates", "--columns=application,branch,commit")
CATALOGUE_ARGS = ("remote-ls", "--system", "--app", "--columns=application,name", REMOTE)

LONG = 3600  # seconds: downloads can be large; the registry allows up to an hour


# ---------------------------------------------------------------- argument builders (pure)

def update_apps_args() -> tuple[str, ...]:
    return ("update", "-y")


def install_args(app: str) -> tuple[str, ...]:
    # "--" ends option parsing, so neither the remote nor the app ID can be read as an option.
    return ("install", "-y", "--system", "--", REMOTE, app)


def remote_info_args(app: str) -> tuple[str, ...]:
    return ("remote-info", "--system", "--", REMOTE, app)


def uninstall_args(app: str, scope: str) -> tuple[str, ...]:
    return ("uninstall", "-y", SCOPES[scope], "--", app)


SYSTEM_UPDATE_ARGS = ("upgrade",)
SYSTEM_ROLLBACK_ARGS = ("rollback",)
CLEAN_CACHE_ARGS = ("cleanup", "--repomd")


# ---------------------------------------------------------------- parsers (pure)

def parse_installed(text: str) -> dict[tuple[str, str], str]:
    """{(app ID, 'All users' | 'Just me'): installed commit}."""
    out = {}
    for app, inst, commit in _tsv(text, 3):
        if app:
            out[(app, INSTALLATION_NAMES.get(inst, inst))] = commit
    return out


def parse_status(text: str) -> dict:
    data = json.loads(text)
    if not isinstance(data.get("deployments"), list):
        raise ValueError("no deployments")
    return data


def rollback_target(data: dict) -> tuple[dict | None, str]:
    """What `rpm-ostree rollback` would make the default, and a plain description.

    rpm-ostree's rule (it asks libostree for the "pending" and "rollback" deployments): the
    rollback deployment is the first one listed *after* the running one, and it becomes the
    default. Only when there is none, but something waits *before* the running one (a staged
    update), does the running version go back on top, so the waiting update is not used."""
    deps = data["deployments"]
    booted = next((i for i, d in enumerate(deps) if d.get("booted")), None)
    if booted is None:
        return None, "The running system version could not be found."
    if booted + 1 < len(deps):
        what = "The previous version is used again after the next restart."
        if booted > 0:
            what += " The update waiting for a restart is not used."
        return deps[booted + 1], what
    if booted > 0:
        return deps[booted], "The waiting update is cancelled; the current version keeps being used."
    return None, "There is no previous system version to go back to."


def _version(d: dict) -> str:
    return d.get("version") or d.get("checksum", "")[:12] or "unknown version"


def _status_fingerprint(text: str) -> str:
    data = parse_status(text)
    return "|".join(f"{d.get('checksum', '')}:{int(bool(d.get('booted')))}:{int(bool(d.get('staged')))}"
                    for d in data["deployments"])


# ---------------------------------------------------------------- shared helpers (read-only effects)

def _installed(ctx) -> dict[tuple[str, str], str]:
    res = ctx.executor.run("flatpak", INSTALLED_ARGS, timeout=30)
    if not res.ok:
        raise RuntimeError("flatpak could not list the installed apps")
    return parse_installed(res.stdout)


def _status(ctx) -> dict:
    res = ctx.executor.run("rpm-ostree", RPM_OSTREE_ARGS, timeout=30)
    if not res.ok:
        raise RuntimeError("rpm-ostree could not report the system status")
    return parse_status(res.stdout)


def _changed(name: str, done: str, nothing: str | None = None, nothing_marker: str = ""):
    """Parser for a program that changes something: success text, or 'nothing to do'."""
    def parse(r) -> Result:
        if nothing and nothing_marker and nothing_marker in (r.stdout + r.stderr):
            return Result(Status.OK, nothing)
        return Result(Status.OK, done)
    return parse


# ---------------------------------------------------------------- update apps

def preview_update_apps(_params, ctx) -> Result:
    def parse(r) -> Result:
        rows = [(n or a, a, v or "—", b) for n, a, v, b in _tsv(r.stdout, 4)]
        if not rows:
            return Result(Status.OK, "Everything is up to date. Running this would change nothing.")
        return Result(Status.WARNING, f"{len(rows)} update(s) would be installed.",
                      (Table("Would be updated", ("Name", "ID", "New version", "Branch"), tuple(rows)),))
    return run_program(ctx, "flatpak", UPDATES_PREVIEW_ARGS, parse, timeout=60)


def fingerprint_update_apps(_params, ctx) -> str:
    res = ctx.executor.run("flatpak", UPDATES_FINGERPRINT_ARGS, timeout=60)
    if not res.ok:
        raise RuntimeError("flatpak could not list updates")
    return "\n".join(sorted(line.strip() for line in res.stdout.splitlines() if line.strip()))


def run_update_apps(_params, ctx) -> Result:
    return run_program(ctx, "flatpak", update_apps_args(),
                       _changed("flatpak", "Apps updated.", "Nothing needed updating.", "Nothing to do"),
                       timeout=LONG, changes=True)


# ---------------------------------------------------------------- install an app

INSTALL_PARAMS = ParamSchema((Identifier("app", "App", FLATPAK_APP_ID),))


def install_choices(ctx) -> dict:
    res = ctx.executor.run("flatpak", CATALOGUE_ARGS, timeout=90)
    if not res.ok:
        raise RuntimeError(f"the {REMOTE} catalogue could not be read")
    out = {}
    for app, name in _tsv(res.stdout, 2):
        try:
            INSTALL_PARAMS.validate({"app": app})
        except ParamError:
            continue
        out[app] = f"{name} ({app})" if name and name != app else app
    return {"app": sorted(out.items(), key=lambda kv: kv[1].lower())}


def preview_install(params, ctx) -> Result:
    app = params["app"]
    if (app, "All users") in _installed(ctx):
        return Result(Status.FAILED, f"{app} is already installed for all users. Nothing to do.")

    def parse(r) -> Result:
        info = parse_flatpak_info(app, r.stdout)
        return Result(Status.OK, f"Would install {info.summary} for all users, from {REMOTE}.", info.sections)
    return run_program(ctx, "flatpak", remote_info_args(app), parse, timeout=30)


def fingerprint_install(params, ctx) -> str:
    return "installed" if (params["app"], "All users") in _installed(ctx) else "absent"


def run_install(params, ctx) -> Result:
    app = params["app"]
    return run_program(ctx, "flatpak", install_args(app), _changed("flatpak", f"{app} is installed."),
                       timeout=LONG, changes=True)


# ---------------------------------------------------------------- remove an app

REMOVE_PARAMS = ParamSchema((Identifier("app", "App", FLATPAK_APP_ID),
                             Choice("scope", "Installed for", tuple(SCOPES))))


def remove_choices(ctx) -> dict:
    apps = sorted({app for app, _scope in _installed(ctx)})
    out = []
    for app in apps:
        try:
            REMOVE_PARAMS.validate({"app": app, "scope": "All users"})
        except ParamError:
            continue
        out.append((app, app))
    return {"app": out}


def preview_remove(params, ctx) -> Result:
    app, scope = params["app"], params["scope"]
    installed = _installed(ctx)
    if (app, scope) not in installed:
        where = [s for (a, s) in installed if a == app]
        hint = f" It is installed for: {', '.join(where)}." if where else ""
        return Result(Status.FAILED, f"{app} is not installed for “{scope}”. Nothing to do.{hint}")
    return Result(Status.OK, f"Would remove {app} ({scope.lower()}).", (KeyValue("What happens", (
        ("App", app), ("Installed for", scope),
        ("Your files and settings for it", "Kept (they stay in your home folder)"),
        ("Shared runtimes", "Kept; not removed by this"),
        ("To undo", "Install it again"),
    )),))


def fingerprint_remove(params, ctx) -> str:
    return _installed(ctx).get((params["app"], params["scope"]), "absent")


def run_remove(params, ctx) -> Result:
    app, scope = params["app"], params["scope"]
    return run_program(ctx, "flatpak", uninstall_args(app, scope), _changed("flatpak", f"{app} was removed."),
                       timeout=600, changes=True)


# ---------------------------------------------------------------- system update

def preview_system_update(_params, ctx) -> Result:
    if (no := image_only(ctx)) is not None:  # Phase 6: rpm-ostree systems only
        return no
    def parse(r) -> Result:
        data = parse_status(r.stdout)
        if data.get("transaction"):
            return Result(Status.FAILED, "Another system change is in progress. Try again when it has finished.")
        deps = data["deployments"]
        booted = next((d for d in deps if d.get("booted")), None)
        staged = next((d for d in deps if d.get("staged")), None)
        cached = data.get("cached-update") or {}
        pairs = [("Running now", _version(booted) if booted else "unknown"),
                 ("Image", _image(booted) if booted else "—")]
        if staged:
            pairs.append(("Already waiting", f"{_version(staged)} (it is replaced if a newer one is found)"))
        pairs.append(("Newer version seen by the last check", cached.get("version") or "None (this checks again)"))
        pairs += [("What happens", "The new version is downloaded and installed beside the current one. "
                                   "Nothing changes until you restart."),
                  ("If something goes wrong", "Choose the previous version at startup, or use "
                                              "“Roll Back the System”.")]
        return Result(Status.OK, "Would download and install the latest system version.",
                      (KeyValue("System update", tuple(pairs)),))
    return run_program(ctx, "rpm-ostree", RPM_OSTREE_ARGS, parse, timeout=30)


def fingerprint_system(_params, ctx) -> str:
    if image_only(ctx) is not None:
        raise RuntimeError("not an image-based system")
    res = ctx.executor.run("rpm-ostree", RPM_OSTREE_ARGS, timeout=30)
    if not res.ok:
        raise RuntimeError("rpm-ostree could not report the system status")
    return _status_fingerprint(res.stdout)


def run_system_update(_params, ctx) -> Result:
    if (no := image_only(ctx)) is not None:  # Phase 6: rpm-ostree systems only
        return no
    return run_program(ctx, "rpm-ostree", SYSTEM_UPDATE_ARGS,
                       _changed("rpm-ostree", "The update is installed. Restart to use it.",
                                "No newer system version is available.", "No upgrade available"),
                       timeout=LONG, changes=True)


# ---------------------------------------------------------------- system rollback

def preview_system_rollback(_params, ctx) -> Result:
    if (no := image_only(ctx)) is not None:  # Phase 6: rpm-ostree systems only
        return no
    def parse(r) -> Result:
        data = parse_status(r.stdout)
        if data.get("transaction"):
            return Result(Status.FAILED, "Another system change is in progress. Try again when it has finished.")
        target, what = rollback_target(data)
        if target is None:
            return Result(Status.FAILED, what)
        booted = next(d for d in data["deployments"] if d.get("booted"))
        return Result(Status.OK, what, (KeyValue("System rollback", (
            ("Running now", _version(booted)),
            ("Used after the next restart", _version(target)),
            ("Image", _image(target)),
            ("To undo", "Run this again before restarting; the version running now is then kept"),
        )),))
    return run_program(ctx, "rpm-ostree", RPM_OSTREE_ARGS, parse, timeout=30)


def run_system_rollback(_params, ctx) -> Result:
    if (no := image_only(ctx)) is not None:  # Phase 6: rpm-ostree systems only
        return no
    return run_program(ctx, "rpm-ostree", SYSTEM_ROLLBACK_ARGS,
                       _changed("rpm-ostree", "Done. The change takes effect after the next restart."), timeout=300, changes=True)


# ---------------------------------------------------------------- cache clean-up (low)

def run_clean_cache(_params, ctx) -> Result:
    if (no := image_only(ctx)) is not None:  # Phase 6: rpm-ostree systems only
        return no
    return run_program(ctx, "rpm-ostree", CLEAN_CACHE_ARGS,
                       _changed("rpm-ostree", "Cached package lists were removed. They are downloaded again "
                                              "when needed."), timeout=300, changes=True)


# ---------------------------------------------------------------- registration

def register(reg: Registry) -> None:
    cat = Category.MAINTENANCE
    reg.register(Operation(
        id="maintenance.update_apps", title="Update Apps", category=cat,
        summary="Installs every available Flatpak app update. Shows the list first and asks before changing anything.",
        risk=RiskLevel.MODERATE, effects=(Effect.CHANGES_APPS, Effect.CONTACTS_INTERNET), run=run_update_apps,
        preview=preview_update_apps, fingerprint=fingerprint_update_apps, timeout_s=LONG,
        reversible=Reversibility.NONE, undo_hint="Flatpak can go back to an older version of one app from a "
                                                 "terminal (flatpak update --commit); this app does not do that yet.",
        technical="flatpak update -y", keywords=("update", "upgrade", "apps", "flatpak")))
    reg.register(Operation(
        id="maintenance.install_app", title="Install an App", category=cat,
        summary=f"Installs an app from {REMOTE} for all users. Shows its details first and asks before installing.",
        risk=RiskLevel.MODERATE, effects=(Effect.CHANGES_APPS, Effect.CONTACTS_INTERNET), run=run_install,
        preview=preview_install, fingerprint=fingerprint_install, params=INSTALL_PARAMS, choices=install_choices,
        timeout_s=LONG, reversible=Reversibility.UNDO, undo_hint="Remove it with “Remove an App”.",
        technical=f"flatpak install -y --system -- {REMOTE} <app ID>",
        keywords=("install", "add", "app", "flatpak", "store", "flathub")))
    reg.register(Operation(
        id="maintenance.remove_app", title="Remove an App", category=cat,
        summary="Removes an installed Flatpak app. Your files and settings for it are kept.",
        risk=RiskLevel.MODERATE, effects=(Effect.CHANGES_APPS,), run=run_remove,
        preview=preview_remove, fingerprint=fingerprint_remove, params=REMOVE_PARAMS, choices=remove_choices,
        timeout_s=600, reversible=Reversibility.UNDO, undo_hint="Install it again with “Install an App”.",
        technical="flatpak uninstall -y --system|--user -- <app ID>",
        keywords=("remove", "uninstall", "delete app", "flatpak")))
    reg.register(Operation(
        id="maintenance.system_update", title="Update the System", category=cat,
        summary="Downloads and installs the latest system version beside the current one. It is used after "
                "a restart, and the current version stays available to go back to.",
        risk=RiskLevel.MODERATE, effects=(Effect.CHANGES_SYSTEM, Effect.CONTACTS_INTERNET), run=run_system_update,
        preview=preview_system_update, fingerprint=fingerprint_system, timeout_s=LONG,
        reversible=Reversibility.ROLLBACK, undo_hint="Use “Roll Back the System”, or pick the previous "
                                                     "version in the startup menu.",
        technical="rpm-ostree upgrade", keywords=("update", "upgrade", "system", "os", "rpm-ostree")))
    reg.register(Operation(
        id="maintenance.system_rollback", title="Roll Back the System", category=cat,
        summary="Goes back to the previous system version at the next restart, or cancels an update that is "
                "waiting for a restart.",
        risk=RiskLevel.MODERATE, effects=(Effect.CHANGES_SYSTEM,), run=run_system_rollback,
        preview=preview_system_rollback, fingerprint=fingerprint_system, timeout_s=300,
        reversible=Reversibility.ROLLBACK, undo_hint="Roll back again before restarting.",
        technical="rpm-ostree rollback", keywords=("rollback", "undo update", "previous", "revert", "system")))
    reg.register(Operation(
        id="maintenance.clean_cache", title="Clean Up Package Lists", category=cat,
        summary="Removes cached package lists the system keeps for updates. They are downloaded again when needed.",
        risk=RiskLevel.LOW, effects=(Effect.DELETES_CACHE,), run=run_clean_cache, timeout_s=300,
        reversible=Reversibility.NONE, undo_hint="Nothing to undo: the lists are downloaded again when needed.",
        technical="rpm-ostree cleanup --repomd", keywords=("clean", "cache", "space", "tidy")))
