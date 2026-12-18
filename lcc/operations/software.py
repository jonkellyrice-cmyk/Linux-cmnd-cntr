"""Software: installed Flatpak apps and available updates. Read-only."""
from __future__ import annotations

from lcc.backends.exec import ProgramUnavailable
from lcc.core.model import Effect, KeyValue, Result, RiskLevel, Status, Table
from lcc.core.registry import Category, Operation, Registry
from lcc.operations._common import run_program

FLATPAK_LIST_ARGS = ("list", "--app", "--columns=name,application,version,branch,installation")
FLATPAK_UPDATES_ARGS = ("remote-ls", "--updates", "--app", "--columns=name,application,version")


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


def build_updates(os_info: Result | None, flatpak_rows: list[tuple[str, ...]] | None, flatpak_error: str | None) -> Result:
    sections = []
    pending = 0
    unknown = False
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
                status_text = "No update found by the last automatic check"
            sections.append(KeyValue("System", (("System update", status_text),)))
        elif os_info.status is not Status.UNSUPPORTED:
            unknown = True
            sections.append(KeyValue("System", (("System update", "Could not be checked"),)))
    if flatpak_rows is not None:
        pending += len(flatpak_rows)
        if flatpak_rows:
            sections.append(Table("App updates available", ("App", "App ID", "New version"), tuple(flatpak_rows)))
        else:
            sections.append(KeyValue("Apps", (("App updates", "All apps are up to date"),)))
    else:
        unknown = True
        sections.append(KeyValue("Apps", (("App updates", f"Could not be checked: {flatpak_error or 'unknown error'}"),)))
    if os_info is None and flatpak_rows is None and flatpak_error == "Flatpak is not installed":
        return Result(Status.UNSUPPORTED, "Neither image-based updates nor Flatpak are available here.", tuple(sections))
    if pending:
        return Result(Status.WARNING, f"{pending} update(s) available.", tuple(sections))
    if unknown:
        return Result(Status.UNKNOWN, "Some updates could not be checked.", tuple(sections))
    return Result(Status.OK, "Everything is up to date.", tuple(sections))


def run_updates(_params, ctx) -> Result:
    from lcc.operations.system import RPM_OSTREE_ARGS, parse_rpm_ostree

    os_info = None
    if ctx.platform.is_atomic or ctx.executor.available("rpm-ostree"):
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
    r = build_updates(os_info, fp_rows, fp_err)
    return Result(r.status, r.summary, r.sections,
                  technical="rpm-ostree status --json (cached-update)\nflatpak " + " ".join(FLATPAK_UPDATES_ARGS))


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
        timeout_s=100, technical="rpm-ostree status --json; flatpak remote-ls --updates",
        keywords=("update", "upgrade", "outdated", "windows update")))
