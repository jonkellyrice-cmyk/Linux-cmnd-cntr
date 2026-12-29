"""Update Linux Command Center itself, for a copy installed with packaging/install.sh.

The preview shows the version installed and what is new on the app's GitHub repository (main
branch). Running it asks for an administrator password (Polkit, through pkexec) and installs
exactly the newest version the preview showed; see lcc.backends.app_update for how. A copy
installed as the RPM is updated with the system instead.
"""
from __future__ import annotations

from lcc.backends.app_update import COMMIT, REPOSITORY, UpdateUnavailable
from lcc.core.model import Effect, KeyValue, Result, RiskLevel, Status, Table
from lcc.core.registry import Category, Operation, Registry, Reversibility

NOT_HERE = ("This copy of the app was not installed with its installer (packaging/install.sh), so it cannot "
            "update itself. If it was installed as a package, it is updated with the system.")


def _updater(ctx):
    return ctx.app_update


def preview_update_self(_params, ctx) -> Result:
    up = _updater(ctx)
    if not up.installed_here():
        return Result(Status.UNSUPPORTED, NOT_HERE)
    try:
        latest = up.latest()
    except UpdateUnavailable as exc:
        return Result(Status.FAILED, f"Could not check for a newer version: {exc}.")
    installed = up.installed_commit()
    pairs = [("Installed now", installed[:7] if installed else "Not recorded (installed before updates were "
                                                                "offered)"),
             ("Newest", f"{latest.short} ({latest.date}): {latest.title}"),
             ("From", f"github.com/{REPOSITORY}, main branch"),
             ("What happens", "The system asks for your password. The newest version is downloaded and "
                              "installed in place of this one, then you restart the app."),
             ("If something goes wrong", "The version installed now keeps working until the new one is "
                                         "completely installed.")]
    if installed == latest.commit:
        return Result(Status.OK, "This is already the newest version. Running this would reinstall it.",
                      (KeyValue("Update Linux Command Center", tuple(pairs)),))
    sections = [KeyValue("Update Linux Command Center", tuple(pairs))]
    if not installed:
        return Result(Status.WARNING, f"The newest version is {latest.short}.", tuple(sections))
    try:
        relation, changes = up.changes(installed, latest.commit)
    except UpdateUnavailable:  # GitHub does not know the installed commit (a local or unpublished version)
        relation, changes = "unknown", []
    if relation == "ahead":
        if changes:
            sections.append(Table("What is new", ("Date", "Change"), tuple((c.date, c.title) for c in changes)))
        return Result(Status.WARNING, f"A newer version is available: {latest.short}.", tuple(sections))
    if relation == "behind":
        return Result(Status.WARNING, f"The installed version is newer than the main branch. Running this would "
                      f"go back to {latest.short}.", tuple(sections))
    return Result(Status.WARNING, f"The installed version is not on the main branch. Running this would install "
                  f"its newest version, {latest.short}.", tuple(sections))


def fingerprint_update_self(_params, ctx) -> str:
    up = _updater(ctx)
    if not up.installed_here():
        raise RuntimeError("not installed with the installer")
    try:
        return up.latest().commit
    except UpdateUnavailable as exc:
        raise RuntimeError(str(exc)) from exc


def run_update_self(_params, _ctx) -> Result:
    """Never used by the service (it calls run_update_confirmed); refuses any other caller."""
    return Result(Status.FAILED, "This update must be previewed and confirmed first.")


# What the helper's exit code means (packaging/update-helper). pkexec itself returns 126 when the
# password prompt is closed or permission is refused, and 127 when authentication fails; the
# helper never uses those.
HELPER_EXITS = {
    3: (Status.FAILED, "The update was not installed: the newest version could not be downloaded, or it changed "
                       "since the preview. Nothing was changed. Preview it again."),
    4: (Status.FAILED, "The update failed while installing. The version installed before is still in place."),
    5: (Status.WARNING, "The new version is installed, but the app menu entry or the command could not be updated. "
                        "Restart the app; if it does not open from the menu, run the update again."),
}


def run_update_confirmed(_params, ctx, confirmed: str) -> Result:
    """Install exactly the commit the person confirmed (the service has just checked that it is
    still the newest)."""
    up = _updater(ctx)
    if not up.installed_here():
        return Result(Status.UNSUPPORTED, NOT_HERE)
    if not COMMIT.match(confirmed or ""):
        return Result(Status.FAILED, "Could not tell which version to install. Preview it again.")
    res = up.install(confirmed)
    technical = res.describe()
    if res.timed_out:
        return Result(Status.UNKNOWN, "The update did not finish within 15 minutes. It may still be running. "
                      "Wait a few minutes, then open the app again and check the version.", technical=technical)
    if res.returncode in (126, 127):
        return Result(Status.FAILED, "The update was cancelled: the system did not get permission.",
                      technical=technical)
    if res.returncode in HELPER_EXITS:
        status, summary = HELPER_EXITS[res.returncode]
        return Result(status, summary, technical=technical, raw_output=(res.stderr or res.stdout).strip())
    if not res.ok:
        return Result(Status.FAILED, "The update could not start. Nothing was changed.",
                      technical=technical, raw_output=(res.stderr or res.stdout).strip())
    return Result(Status.OK, f"Updated to {confirmed[:7]}. Restart the app to use the new version.",
                  technical=technical)


def register(reg: Registry) -> None:
    reg.register(Operation(
        id="maintenance.update_self", title="Update Linux Command Center", category=Category.MAINTENANCE,
        summary="Installs the newest version of this app. Shows what is new first and asks before changing "
                "anything.",
        risk=RiskLevel.MODERATE, effects=(Effect.CHANGES_APPS, Effect.CONTACTS_INTERNET), run=run_update_self,
        run_confirmed=run_update_confirmed,
        preview=preview_update_self, fingerprint=fingerprint_update_self, timeout_s=1000,
        reversible=Reversibility.UNDO,
        undo_hint="An earlier version can be installed again from its repository folder with the installer.",
        technical="pkexec /usr/local/lib/linux-command-center/update-helper <commit>",
        keywords=("update", "upgrade", "command center", "this app", "new version", "self")))
