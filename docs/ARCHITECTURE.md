# Architecture

Approved by the owner on 2026-12-18 (Phase 0). The full intake report and roadmap are in
`docs/phase0-proposal.md` (a record of the plan at the time; later phases changed some names).

## Layers

Dependencies point downward only.

```
lcc/ui/          Qt Widgets (PySide6). Calls OperationService only. No subprocess, no D-Bus.
lcc/input/       gamepad input: SDL3 (ctypes, read-only), edge/repeat logic, polling driver.
                 No Qt; lcc/ui/gamepad.py supplies the timer and turns commands into focus moves.
lcc/core/        model (results, risk), params (typed validation), registry (the catalogue),
                 service (the only way to run anything), audit (append-only log),
                 prefs (favourites and recents), export (Markdown, JSON, CSV)
lcc/operations/  one module per category; pure parse/build functions + thin runners
lcc/backends/    exec (allowlisted programs), dbus (read-only client), procfs (/proc, /sys),
                 systemd_control (Phase 4: five fixed systemd requests, authorised by Polkit)
lcc/platform/    os-release and hardware detection; the Context passed to runners;
                 profiles (Phase 6: which family of Linux, and which system-update tool applies)
lcc/selftest/    Phase 7: the one-button self-test (runner, Markdown report, --self-test)
```

## Rules the code enforces

1. **Trusted catalogue.** Operations are Python objects in `lcc/operations`. Nothing loaded from a
   file can add an operation, raise its privileges or lower its risk class.
2. **Risk ceiling.** `lcc/core/service.py: MAX_ENABLED_RISK = HIGH` (raised from `READ_ONLY` to
   `MODERATE` in Phase 3, and to `HIGH` in Phase 4). The service refuses anything above it, before any
   code of the operation runs; Destructive stays refused. Raising it again is a reviewed change in a
   later phase, never a setting. Each session has its own ceiling, at or below the build's, fixed
   when the service is built and read-only afterwards (this stops the app's own code changing it by
   mistake; it is not a barrier against code running inside the app). It defaults to **read-only**; the app uses
   `MODERATE` only with `--enable-maintenance` and `HIGH` only with `--advanced`
   (`lcc/ui/app.py: session_ceiling`). The window's Mode button (and the menu entry's actions) only
   starts a new copy of the app with one of those switches, after a confirmation, and closes the old
   one; it never changes a running session's ceiling (`lcc/ui/main_window.py: MODES, change_mode`). (`tests/core/test_service.py`, `tests/security/`)
3. **Typed parameters.** Unknown keys, wrong types, out-of-range numbers, option-like values
   (`-x`), path characters and shell metacharacters are rejected. (`tests/core/test_params.py`)
4. **No shell.** `lcc/backends/exec.py` runs only programs on its allowlist, from fixed absolute
   paths that must be root-owned and not group/world-writable, and so must every folder above the
   real file. It passes argument lists directly,
   with a rebuilt environment, a time limit and an output cap. The allowlist has one privilege
   tool, `pkexec`, for one use: the app's updater, which only runs its fixed root-owned helper with
   a full commit ID (see “Privileged work”). (`tests/backends/test_exec.py`, `tests/security/`)
5. **Honest results.** Every outcome is OK, Warning, Failed, Not supported or Unknown. Missing
   tools or services report "Not supported", never "healthy". A result that could not actually be
   checked is Unknown, never OK: a log the account may not read, a system update rpm-ostree has
   not looked for, an internet check NetworkManager has turned off, pkcon output with no results.
   A program that changes something and runs out of time is Unknown ("may still finish"), not
   Failed.
6. **Audit.** Every run and refusal (an unknown operation included) is appended to
   `~/.local/state/linux-command-center/audit.jsonl`. If the entry for a change cannot be written,
   its result says so.
7. **Lists offered are not trusted (Phase 2).** An operation may declare a `choices` provider that
   reads the values to offer (installed services, installed apps). It runs through
   `OperationService.options()` with the same lookup, risk ceiling and time limit as a run, and
   only names the operation's declared parameters. The list is what the UI offers; it is not what
   makes a value safe. The service still validates every value by its type before running, list
   providers keep only values that validation accepts, and each value is passed so it can never be
   read as an option (`--unit=<service>`, `flatpak info -- <app>`).
   (`tests/core/test_service_options.py`, `tests/operations/test_phase2_ops.py`)
8. **Preferences name, never define.** `~/.config/linux-command-center/prefs.json` holds favourite
   and recent operation IDs only. On load anything that is not a known operation is dropped, so the
   file cannot add, change or reclassify an operation. It is written atomically, readable only by
   the user. A file over 64 KB or nested too deeply is ignored. (`tests/core/test_prefs.py`)
9. **Exports are inert.** CSV cells that a spreadsheet would read as a formula (`=`, `+`, `-`, `@`)
   are prefixed with an apostrophe, because values such as process names come from the system.
   (`tests/core/test_export.py`)

10. **Preview and confirm (Phase 3).** An operation of moderate risk must have a read-only
    `preview` and a `fingerprint` (a short read-only description of the state it acts on). The
    service runs it only with a confirmation token from `OperationService.preview()`: single use,
    tied to the same operation and parameters, valid for 10 minutes (measured on a clock that
    setting the time cannot change), and refused if the fingerprint is different just before
    running. The registry refuses a Moderate or higher operation without a fingerprint, and the
    service refuses to run one too. A failed preview gives no token. Refusals are audited.
    The UI's confirmation dialog decides nothing; it only passes the token on.
    (`tests/core/test_confirmation.py`, `tests/operations/test_maintenance.py`)
11. **Receipts (Phase 3).** Anything that changes something (Low and above) must say whether it can
    be undone (the registry refuses `NOT_APPLICABLE`), and its result ends with a Receipt section:
    operation, start, finish, outcome and how to undo. The audit log records confirmed runs as
    such. (`tests/core/test_service.py`)
12. **High risk (Phase 4).** A high-risk operation must also have a fingerprint and an undo hint
    (registry). It runs only in Advanced Mode, with the same single-use token, and the confirmation
    dialog adds an “I understand” box. In this build only the five service operations are high risk.
13. **Read-only D-Bus means read-only (Phase 4).** `lcc/backends/dbus.py` sends only the methods in
    `READ_METHODS`, never with the interactive-authorization flag. Without this, a read operation
    could ask systemd for a change while a recent Polkit permission was still remembered. Reads may
    start a system service that starts on demand (for example UDisks), as any file manager does;
    asking D-Bus not to would make drive health unreadable on systems where UDisks is not already
    running.
14. **One narrow way to change systemd (Phase 4).** `lcc/backends/systemd_control.py` can send
    exactly five requests (StartUnit, StopUnit, RestartUnit, EnableUnitFiles, DisableUnitFiles), with
    every argument fixed except one checked `.service` name. Only `lcc/operations/advanced.py` uses it.
    That module refuses protected units under every name (aliases included), at preview and again
    inside the runner. It also refuses a change that systemd would carry over to a protected unit,
    following the chain (up to 200 units; more, or a unit that cannot be read, is refused). A stop
    travels, as systemd's stop jobs do, through every unit that is bound to, requires, is part of,
    is requisite of or propagates a stop from the unit, running or not; a restart only through
    running ones; a protected unit counts if it is running. For a start the check is a heuristic,
    not systemd exactly: it follows the inactive units the unit requires, wants, binds to or
    upholds (and the units each of those conflicts with), but not on through units that are
    already running, because systemd drops those requests and following them would refuse almost
    every start. A protected unit reachable only behind an already-running one can be missed. Enabling or disabling a unit whose
    `[Install]` section names a protected unit in `Also=`, `Alias=`, `WantedBy=`, `RequiredBy=` or
    `UpheldBy=` (or whose install settings cannot be read) is refused, and so is disabling a unit
    another program enabled only until the next restart. A start can therefore be refused when it
    would also start a protected unit that is not running yet: for example starting `libvirtd`
    before any virtual machine has run is refused, because it wants `systemd-machined`.
    Protected: D-Bus, Polkit, `systemd-*`, `debug-shell` (a password-free root console), display
    managers, login sessions and gettys, and anything
    that updates the system or may reboot to apply an update (`rpm-ostree*`, `bootc*`, `uupd*`,
    `greenboot*`, `ublue-update*`). If systemd gives no answer in time, the result says the outcome
    is unknown and shows the service's state, never "failed". `systemctl` stays off the program allowlist: it can also reboot, isolate, mask
    and more. (`tests/security/test_privilege_and_bypass.py`)
15. **Destructive operations: framework only (Phase 5).** A destructive (level 4) operation must
    also have a typed-confirmation phrase (`confirm_phrase`), made read-only from the target at
    preview time (for example a disk's name and size). No other level may have one. It runs only if
    **all** of these hold, checked by `OperationService`, and every refusal is audited:
    - its ID is in `DESTRUCTIVE_APPROVED` in `lcc/core/service.py`, a constant in code that ships
      **empty**. A session may have a destructive ceiling only while that list is not empty, and no
      app switch asks for one, so today nothing destructive can run at all. Each entry is the owner's
      approval of one operation, given in a reviewed change after that operation was tested on loop
      devices in a VM;
    - the session's ceiling is Destructive;
    - it was previewed less than **2 minutes** ago, with the same parameters (single-use token),
      checked when Confirm is pressed and again after the password prompt;
    - the person typed the phrase **exactly** (no trimming, same case); a wrong phrase spends the token;
    - the target's fingerprint is unchanged, checked before the password prompt **and again after
      it**, because the prompt can stay open for minutes;
    - a fresh administrator password was given just now: `lcc/backends/polkit_gate.py` asks Polkit to
      authorize this process for the app's own action `…confirm-destructive`, whose policy
      (`data/io.github.jonkellyrice.LinuxCommandCenter.policy`) is `auth_admin`, never `auth_admin_keep`.
      Without that policy installed, or with no bus, a cancelled prompt, or any error, the answer is no.
      If no answer comes in 5 minutes, the app cancels that prompt and the answer is no. The
      phrase must be printable ASCII, so what is shown is exactly what must be typed.

    **What the fresh-password check is not:** the app asks Polkit about itself and then decides, so it
    proves a person deliberately authenticated; it is not the security boundary. The boundary stays the
    system service that does the work (for example UDisks2), which checks Polkit itself and may accept
    a permission it still remembers. The confirmation dialog adds a text box and keeps **Confirm** off
    until the phrase matches; a gamepad cannot type, so with a gamepad alone a destructive operation can
    only be cancelled. (`tests/core/test_destructive.py`, `tests/backends/test_polkit_gate.py`,
    `tests/ui/test_destructive_ui.py`, `tests/security/test_privilege_and_bypass.py`)

16. **One app, several families of Linux (Phase 6).** `lcc/platform/profiles.py` classifies the
    computer from `/etc/os-release` and `/run/ostree-booted` (pure, no programs run): Bazzite (the
    reference platform) and Fedora Atomic and its derivatives use rpm-ostree; Fedora (`ID=fedora`
    only, not RHEL-like systems), Ubuntu and Debian (and systems based on them) use PackageKit;
    anything else has no system-update operation. Each update operation checks the family **before
    running any program** and refuses with a plain reason elsewhere; an unknown platform counts as
    "anything else", so the check fails closed. `pkcon` runs only from `lcc/operations/packages.py`,
    read-only, with one fixed argument list (`--plain --noninteractive get-updates`) and no user input.
    **There is no package-update operation:** in `pkcon`, `-y` is the same option as
    `--noninteractive`, which stops Polkit from asking and skips the step that shows packages to be
    removed, so it cannot do a previewed, confirmed update. A future one would use PackageKit's D-Bus
    API with a simulated transaction first, after testing on real systems. Package and firmware update
    services (PackageKit, `dnf-*`, `dnf5-*`, `apt-daily*`, unattended-upgrades, snapd, fwupd), AppArmor
    and `gdm3` are protected from Advanced Mode; Debian/Ubuntu's `ssh`, `ufw` (stop, disable) and
    `networking` get the same warnings as their Fedora counterparts.
17. **The self-test only looks (Phase 7).** `lcc/selftest` runs every read-only operation through
    `OperationService.run`, checks the system bus, Polkit and the allowlisted programs with the
    read-only client and `available()`, and for each Low–High operation that has a preview calls
    `OperationService.check_preview`: the operation's list, its preview and its target fingerprint
    (read twice), and nothing else. **This is wider reading than before:** in any session, the
    read-only one included, the self-test reads what Maintenance and Advanced Mode would read (the
    service list, installed apps, the Flathub catalogue, a service's state), and it goes online to do
    so. `check_preview` picks the first value offered itself (callers cannot pass values), refuses
    read-only and destructive operations, writes each check to the activity log as "preview only,
    nothing changed", and **never creates a confirmation token**, so nothing it returns can be
    confirmed. `options()` still keeps to the session's limit. Every Moderate and High operation is
    asked to run once, with the first values offered and no token, to show the service refuses it.
    It asks a second service with the same limit and copies of the operations whose run does
    nothing, so a broken gate would be reported without anything being changed;
    the report says which rule refused it (the confirmation rule, or this session's limit). Low
    operations are not asked, because they run without a confirmation. The report leaves out
    programs' ordinary output, and removes the home folder, user name, computer name and domain,
    MAC and IP addresses, disk serials, UUIDs and machine IDs before it is shown, copied or saved.
    Reports are saved readable by the owner only; a stopped run is not saved.

## Privileged work

The app never runs as root or handles a password. One root helper exists, for updating the app
itself (“Self-update” below); nothing else runs as root.

Phase 3 maintenance runs the ordinary `flatpak` and `rpm-ostree` programs (already on the exec
allowlist) as the user. They are themselves clients of the system services that check Polkit on
every call (Flatpak's system helper, rpm-ostreed), so Polkit, through the desktop's own prompt,
decides whether the change is allowed. This differs from the Phase 0 plan of calling those D-Bus
services directly: Flatpak's system helper has no public, stable D-Bus API for clients, and
rpm-ostreed's needs its own transaction protocol. Using the programs keeps authorisation the same
(Polkit, per call) with much less new code. Direct D-Bus can replace it later.

`flatpak` runs with `-y` and never `--noninteractive`, because that flag also tells Flatpak not to
let Polkit ask, so a system-wide change could only fail. Programs still run with no terminal
(stdin is `/dev/null`); the permission prompt comes from the desktop's Polkit agent, not a
terminal. **That this works on Bazzite is not yet verified.**

Phase 4 service management calls systemd's own D-Bus API directly (it is public and stable), through
`lcc/backends/systemd_control.py`. Each call carries the `ALLOW_INTERACTIVE_AUTHORIZATION` flag, so
systemd asks Polkit (action `org.freedesktop.systemd1.manage-units` or `manage-unit-files`), which may
show the desktop prompt. A refusal is reported as “Permission was not given”. Polkit's default for
these actions remembers a permission for a few minutes (`auth_admin_keep`); this app does not change
Polkit's configuration. The app does not call `Reload` after enabling or disabling: that is a
separate, system-wide permission, and the change still takes effect at the next startup.

Phase 6 adds no new way to change anything: on Fedora, Ubuntu and Debian the app only lists package
updates (`pkcon get-updates`, read-only). `pkcon` is not installed by default on every Ubuntu or
Debian system (package `packagekit-tools`); without it the check says so. **None of this has run on
a real Fedora, Ubuntu or Debian system.**

**No custom helper for system changes.** Every Phase 4 operation has an existing Polkit-checked
service, so none is justified. If a later operation has no such service, a helper gets its own
design and review, as the updater's did.

### Self-update

“Update Linux Command Center” (Moderate) exists only for a copy installed by
`packaging/install.sh`: one whose root-owned helper,
`/usr/local/lib/linux-command-center/update-helper`, is in place. Nothing else has a way to
replace the app's code, and nothing replaces itself on its own.

- **Preview** (read-only): the installed commit (written by `install.sh` to
  `/usr/local/lib/linux-command-center/source-commit`) and the newest commit on the main branch of
  the fixed repository, from GitHub's public API over HTTPS. The fingerprint is that newest commit.
- **Run:** the service checks the fingerprint just before the run, and the run installs exactly
  that commit: `pkexec /usr/local/lib/linux-command-center/update-helper <40-character commit>`.
  `pkexec` uses Polkit's standard `org.freedesktop.policykit.exec` action, which asks for an
  administrator password every time. The app installs no Polkit policy for it.
- **The helper** takes one argument, a full commit ID, and nothing else (pkexec clears the
  environment). It downloads the fixed repository's main branch with git, into a root-only temporary
  folder, and refuses unless the newest commit is exactly the one given. It then runs that commit's
  `install.sh`, which builds the new copy beside the old one and swaps it in only when complete. Git
  checks every file against the commit. A failed download or install leaves the old copy working.
- **Trust:** the update trusts the main branch of the app's GitHub repository, exactly as running
  `git pull` and `sudo ./packaging/install.sh` by hand does. It adds no other source.
- **Afterwards** the app offers to restart in the same mode.
- `pkexec` appears only in `lcc/backends/app_update.py` and the allowlist, and only the update
  operation reaches the updater. (`tests/security/test_privilege_and_bypass.py`,
  `tests/operations/test_app_update.py`)
- The RPM, once published, is updated with the system instead; the button says so there.

## Look

The app uses Qt's standard widgets and the palette, so with the system's own Qt (the RPM) KDE
styles it natively with Breeze. The stopgap installer brings its own Qt, which cannot load KDE's
plugins; in a KDE or Gaming Mode session `lcc/ui/desktop_look.py` then reads Plasma's settings
(`kdeglobals` and the colour scheme it names, system then user, as KDE cascades them) and applies
the colours with the accent, the fonts and the icon theme, using the Fusion style, which is close
to Breeze but not identical. The status and risk markers take the scheme's own positive, neutral,
negative and focus colours. It only reads those files (256 KB at most, a scheme name cannot leave
the scheme folders), changes nothing else, and any problem leaves Qt's default look. A changed
Plasma theme applies the next time the app starts. `LCC_DEBUG_LOOK=1` prints what it did.

## Gamepad

Ported from yafti-gtk (Phase 1b). SDL3 is loaded from the system library and only reads button and
stick state. Input is polled only while the main window is the active window and no modal dialog
or popup is open; after any focus change a button must be released before it counts again.
Commands only move focus, switch category, focus or clear search, change a list's value, toggle a
favourite, or press a focused **Run**, Self-Test or dialog button (the confirmation and Self-Test
windows take gamepad input too), so a gamepad can do nothing the mouse cannot, and every run still goes through
`OperationService`. Without SDL3 the app runs normally without gamepad support.

| Button | Action |
|---|---|
| D-pad / left stick up, down | Move between choice lists and Run buttons (up from the first goes to search) |
| D-pad left, right | Change the focused choice (Phase 2) |
| A (✕) | Run (or preview) the focused operation; on a choice list, move to that card's Run button |
| Y (△) | Add or remove the focused operation from favourites (Phase 2) |
| B (○) | Clear the search; if empty, go to the category list |
| X (▢) | Search |
| LB / RB | Previous / next category |

In the Phase 3 confirmation dialog (and Phase 4's, which adds an “I understand” box between them),
the pad is used for that dialog only: the D-pad moves between
**Cancel** and **Confirm**, A presses the focused button, and B cancels. Cancel has the focus when the
dialog opens, and a button held when it opens must be released before it counts.

## Open decisions

- **Phase 5 policy file.** `data/io.github.jonkellyrice.LinuxCommandCenter.policy` must be installed
  to `/usr/share/polkit-1/actions/` before any destructive operation could run. Nothing installs it
  yet (R1 is decided, but installing it is the owner's separate decision); until it is installed, destructive operations are refused even if approved.

- **R1 – Distribution: decided (owner, 2026-12-27): an RPM, published on COPR, with
  `packaging/install.sh` as a stopgap.** Flatpak was turned down: its sandbox hides host processes,
  `nvidia-smi` and `/run/udev`, and reaching the host needs `flatpak-spawn --host`, which can run
  any command and so undoes the allowlist; it also cannot install a Polkit policy. The RPM puts the
  code in root-owned `/usr/lib/python3.*/site-packages`, lists its Fedora dependencies by hand, and
  marks the files as RPM's (no pip `RECORD`). The stopgap installs into a root-owned folder under
  `/usr/local`: it builds from a private copy of the checkout, refuses symbolic links and special
  files in it, installs only the exact wheels and hashes in `packaging/requirements.lock`
  (`--require-hashes --only-binary=:all:`, pip `--isolated`), builds beside the old copy and swaps,
  and its launcher reports a changed Python instead of failing silently. Neither
  installs the Phase 5 policy file; that stays a separate decision. Publishing (creating the COPR
  project and the first release) needs the owner's yes.
- **CI.** The inherited `.github/workflows/create-release.yml` runs only when started by hand
  (workflow_dispatch) on `main`; pushes and pull requests no longer trigger it. When started, it
  publishes a release if the metainfo version (read from `data/io.github.jonkellyrice.LinuxCommandCenter.metainfo.xml`)
  is higher than the latest tag; this fork has no tags, so a first run would publish `v0.1.0`. It runs
  no tests; a test workflow is a later decision. `.github/workflows/build-rpm.yml` is also started only by hand: it
  builds the RPM on the newest Fedora release and Fedora 44 (installing every `BuildRequires`; a test
  checks the list), runs rpmlint, installs it in a throwaway container and runs the
  self-test there (exit code 2 means the self-test crashed; the report must appear), and keeps the RPM
  as a download on the run's page, which anyone signed in to GitHub can fetch on a public repository.
  It has read-only permissions, keeps no credentials, and publishes no release or COPR build.
