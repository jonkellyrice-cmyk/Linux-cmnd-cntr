"""Software: installed Flatpak apps and available updates. Read-only."""
from __future__ import annotations

import re

from lcc.backends.exec import ProgramUnavailable
from lcc.core.model import Effect, KeyValue, Result, RiskLevel, Status, Table
from lcc.core.params import FLATPAK_APP_ID, Identifier, ParamError, ParamSchema
from lcc.core.registry import Category, Operation, Registry
from lcc.operations._common import run_program

FLATPAK_LIST_ARGS = ("list", "--app", "--columns=name,application,version,branch,installation")
# No --app: runtimes (the Platform, the NVIDIA GL extensions) are updates too.
FLATPAK_UPDATES_ARGS = ("remote-ls", "--updates", "--columns=name,application,version")


def _tsv(text: str, width: int) -> list[tuple[str, ...]]:
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        parts += [""] * (width - len(parts))
        rows.append(tuple(p.strip() for p in parts[:width]))
    return rows


def parse_flatpak_list(text: str) -> Result:
    rows = _tsv(text, 5)
    rows = [(n or a, a, v or "—", b, {"system": "All users", "user": "Just me"}.get(i, i)) for n, a, v, b, i in rows]
    rows.sort(key=lambda r: r[0].lower())
    return Result(Status.OK, f"{len(rows)} app{'s' if len(rows) != 1 else ''} installed from Flatpak.",
                  (Table("Installed apps", ("App", "App ID", "Version", "Branch", "Installed for"), tuple(rows)),))


def run_flatpaks(_params, ctx) -> Result:
    return run_program(ctx, "flatpak", FLATPAK_LIST_ARGS, lambda r: parse_flatpak_list(r.stdout), timeout=30)


def parse_flatpak_updates(text: str) -> list[tuple[str, ...]]:
    return [(n or a, a, v or "—") for n, a, v in _tsv(text, 3)]


def build_updates(os_info: Result | None, flatpak_rows: list[tuple[str, ...]] | None, flatpak_error: str | None,
                  packages: Result | None = None) -> Result:
    sections = []
    pending = 0
    unknown = False
    # Phase 6: on package-based systems, the PackageKit check stands in for the image check.
    if packages is not None:
        table = next((s for s in packages.sections if isinstance(s, Table)), None)
        if packages.status in (Status.OK, Status.WARNING):
            count = sum(1 for row in table.rows if row[0] != "Held back") if table else 0
            pending += count
            sections.append(KeyValue("System", (("System packages", f"{count} update(s) available" if count
                                                  else "Up to date"),)))
        elif packages.status is not Status.UNSUPPORTED:
            unknown = True
            sections.append(KeyValue("System", (("System packages", "Could not be checked"),)))
    if os_info is not None:
        kv = next((s for s in os_info.sections if isinstance(s, KeyValue)), None)
        if os_info.status in (Status.OK,) and kv:
            d = dict(kv.pairs)
            sys_line = d.get("Newer version available")
            staged = d.get("Update downloaded and waiting") == "Yes"
            if staged:
                status_text = "Installed; restart to use it"
            elif sys_line:
                status_text = f"Available: {sys_line}"
                pending += 1
            else:
                # rpm-ostree only knows about a newer version after its own automatic check,
                # which Bazzite leaves off (it updates with its own updater). So "nothing
                # known" is not "up to date".
                status_text = ("Not known: no automatic check has reported one. "
                               "Update the System shows what is available.")
                unknown = True
            sections.append(KeyValue("System", (("System update", status_text),)))
        elif os_info.status is not Status.UNSUPPORTED:
            unknown = True
            sections.append(KeyValue("System", (("System update", "Could not be checked"),)))
    if flatpak_rows is not None:
        pending += len(flatpak_rows)
        if flatpak_rows:
            sections.append(Table("App and runtime updates available", ("Name", "ID", "New version"),
                                  tuple(flatpak_rows)))
        else:
            sections.append(KeyValue("Apps", (("App updates", "All apps are up to date"),)))
    else:
        unknown = True
        sections.append(KeyValue("Apps", (("App updates", f"Could not be checked: {flatpak_error or 'unknown error'}"),)))
    if os_info is None and packages is None and flatpak_rows is None and flatpak_error == "Flatpak is not installed":
        return Result(Status.UNSUPPORTED, "Neither image-based updates nor Flatpak are available here.", tuple(sections))
    if pending:
        return Result(Status.WARNING, f"{pending} update(s) available.", tuple(sections))
    if unknown:
        return Result(Status.UNKNOWN, "Some updates could not be checked; see below.", tuple(sections))
    return Result(Status.OK, "Everything is up to date.", tuple(sections))


def run_updates(_params, ctx) -> Result:
    from lcc.operations.system import RPM_OSTREE_ARGS, parse_rpm_ostree

    from lcc.operations.system import image_only

    os_info = None
    if image_only(ctx) is None:  # Phase 6: only image-based systems have rpm-ostree updates
        os_info = run_program(ctx, "rpm-ostree", RPM_OSTREE_ARGS, lambda r: parse_rpm_ostree(r.stdout), timeout=30)
    fp_rows, fp_err = None, None
    try:
        res = ctx.executor.run("flatpak", FLATPAK_UPDATES_ARGS, timeout=60)
        if res.ok:
            fp_rows = parse_flatpak_updates(res.stdout)
        else:
            fp_err = "timed out" if res.timed_out else (res.stderr.strip().splitlines() or ["error"])[-1]
    except ProgramUnavailable:
        fp_err = "Flatpak is not installed"
    from lcc.operations import packages as pk

    pk_info = None
    if pk._unsupported(ctx) is None:
        pk_info = pk.run_check({}, ctx)
    r = build_updates(os_info, fp_rows, fp_err, pk_info)
    first = ("pkcon " + " ".join(pk.GET_UPDATES_ARGS)) if pk_info is not None else "rpm-ostree status --json (cached-update)"
    return Result(r.status, r.summary, r.sections,
                  technical=first + "\nflatpak " + " ".join(FLATPAK_UPDATES_ARGS))


# ---------------------------------------------------------------- details of one app (Phase 2)

APP_PARAMS = ParamSchema((Identifier("app", "App", FLATPAK_APP_ID),))
_INFO_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z ]{0,30}):\s(.*)$")


def app_info_args(app: str) -> tuple[str, ...]:
    # "--" ends option parsing, so the app ID can never be read as an option.
    return ("info", "--", app)


def app_choices(ctx) -> dict:
    res = ctx.executor.run("flatpak", FLATPAK_LIST_ARGS, timeout=30)
    if not res.ok:
        raise RuntimeError("flatpak could not list the installed apps")
    out = {}
    for name, app, _v, _b, _i in _tsv(res.stdout, 5):
        try:  # offer only IDs the run will accept
            APP_PARAMS.validate({"app": app})
        except ParamError:
            continue
        out[app] = f"{name} ({app})" if name and name != app else app
    return {"app": sorted(out.items(), key=lambda kv: kv[1].lower())}


def parse_flatpak_info(app: str, text: str) -> Result:
    heading, pairs = "", []
    for line in text.splitlines():
        if not line.strip():
            continue
        m = _INFO_LINE.match(line)
        if m and m.group(1).strip() == "ID" and not heading:
            heading = app  # no name line: keep the ID as a detail
            pairs.append((m.group(1).strip(), m.group(2).strip()))
        elif m and (pairs or heading):
            pairs.append((m.group(1).strip(), m.group(2).strip()))
        elif not heading:
            heading = line.strip()
    if not pairs:
        raise ValueError("no details found")
    return Result(Status.OK, heading or app, (KeyValue(f"Details of {app}", tuple(pairs)),))


def run_app_details(params, ctx) -> Result:
    app = params["app"]
    return run_program(ctx, "flatpak", app_info_args(app), lambda r: parse_flatpak_info(app, r.stdout), timeout=30)


def register_phase2(reg: Registry) -> None:
    reg.register(Operation(
        id="software.app_details", title="Show App Details", category=Category.SOFTWARE,
        summary="Choose an installed app and see its version, size, where it came from and what it is built on.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_SOFTWARE,), run=run_app_details, timeout_s=35,
        params=APP_PARAMS, choices=app_choices,
        technical="flatpak info -- <app ID>; list from flatpak " + " ".join(FLATPAK_LIST_ARGS),
        keywords=("app", "flatpak", "details", "version", "size", "info")))


def register(reg: Registry) -> None:
    reg.register(Operation(
        id="software.flatpaks", title="Show Installed Apps", category=Category.SOFTWARE,
        summary="Lists the apps installed from Flatpak (the app store), with their versions.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_SOFTWARE,), run=run_flatpaks, timeout_s=35,
        technical="flatpak " + " ".join(FLATPAK_LIST_ARGS),
        keywords=("apps", "flatpak", "installed", "programs", "software")))
    reg.register(Operation(
        id="software.updates_available", title="Check for Updates", category=Category.SOFTWARE,
        summary="Checks whether a system update or app updates are available. This contacts the internet to "
                "check app updates, but installs nothing.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_SOFTWARE, Effect.CONTACTS_INTERNET), run=run_updates,
        timeout_s=220,  # Phase 6: up to 120 s for PackageKit, then up to 60 s for Flatpak
        technical="rpm-ostree status --json or pkcon get-updates; flatpak remote-ls --updates",
        keywords=("update", "upgrade", "outdated", "windows update")))
    register_phase2(reg)
