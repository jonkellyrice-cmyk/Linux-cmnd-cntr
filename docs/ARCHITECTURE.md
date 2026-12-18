# Architecture

Approved by the owner on 2026-12-18 (Phase 0). The full intake report and roadmap are in
`docs/phase0-proposal.md` on the `claude/youthful-newton-0o2txt` branch.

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
lcc/backends/    exec (allowlisted programs), dbus (read-only client), procfs (/proc, /sys)
lcc/platform/    os-release and hardware detection; the Context passed to runners
```

## Rules the code enforces

1. **Trusted catalogue.** Operations are Python objects in `lcc/operations`. Nothing loaded from a
   file can add an operation, raise its privileges or lower its risk class.
2. **Risk ceiling.** `lcc/core/service.py: MAX_ENABLED_RISK = MODERATE` (raised from `READ_ONLY` in
   Phase 3). The service refuses anything above it, before any code of the operation runs; High and
   Destructive stay refused. Raising it again is a reviewed change in a later phase, never a
   setting. Each session also has its own ceiling, at or below the build's: the app starts
   **read-only** and only uses `MODERATE` when started with `--enable-maintenance`
   (`lcc/ui/app.py: session_ceiling`). (`tests/core/test_service.py`, `tests/ui/test_confirm_ui.py`)
3. **Typed parameters.** Unknown keys, wrong types, out-of-range numbers, option-like values
   (`-x`), path characters and shell metacharacters are rejected. (`tests/core/test_params.py`)
4. **No shell.** `lcc/backends/exec.py` runs only programs on its allowlist, from fixed absolute
   paths that must be root-owned and not group/world-writable. It passes argument lists directly,
   with a rebuilt environment, a time limit and an output cap. (`tests/backends/test_exec.py`)
5. **Honest results.** Every outcome is OK, Warning, Failed, Not supported or Unknown. Missing
   tools or services report "Not supported", never "healthy".
6. **Audit.** Every run and refusal is appended to
   `~/.local/state/linux-command-center/audit.jsonl`.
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
   the user. (`tests/core/test_prefs.py`)
9. **Exports are inert.** CSV cells that a spreadsheet would read as a formula (`=`, `+`, `-`, `@`)
   are prefixed with an apostrophe, because values such as process names come from the system.
   (`tests/core/test_export.py`)

10. **Preview and confirm (Phase 3).** An operation of moderate risk must have a read-only
    `preview` and a `fingerprint` (a short read-only description of the state it acts on). The
    service runs it only with a confirmation token from `OperationService.preview()`: single use,
    tied to the same operation and parameters, valid for 10 minutes, and refused if the fingerprint
    is different just before running. A failed preview gives no token. Refusals are audited.
    The UI's confirmation dialog decides nothing; it only passes the token on.
    (`tests/core/test_confirmation.py`, `tests/operations/test_maintenance.py`)
11. **Receipts (Phase 3).** Anything that changes something (Low and above) must say whether it can
    be undone (the registry refuses `NOT_APPLICABLE`), and its result ends with a Receipt section:
    operation, start, finish, outcome and how to undo. The audit log records confirmed runs as
    such. (`tests/core/test_service.py`)

## Privileged work

No root helper exists, and the app never runs as root or handles a password.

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

Phase 4 (UDisks2, systemd, NetworkManager) follows the same rule. A custom helper is only
considered if an operation has no such service, and it gets its own review.

## Gamepad

Ported from yafti-gtk (Phase 1b). SDL3 is loaded from the system library and only reads button and
stick state. Input is polled only while the main window is the active window and no modal dialog
or popup is open; after any focus change a button must be released before it counts again.
Commands only move focus, switch category, focus or clear search, or press a focused **Run**
button, so a gamepad can do nothing the mouse cannot, and every run still goes through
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

In the Phase 3 confirmation dialog, the pad is used for that dialog only: the D-pad moves between
**Cancel** and **Confirm**, A presses the focused button, and B cancels. Cancel has the focus when the
dialog opens, and a button held when it opens must be released before it counts.

## Open decisions

- **R1 – Distribution.** Flatpak gives a fully graphical install and updates. But its sandbox
  hides host processes and `nvidia-smi`, and `/run/udev` (needed by `lsblk`). Decide at the end of
  Phase 1, with measurements.
- **CI.** The inherited `.github/workflows/create-release.yml` runs only when started by hand
  (workflow_dispatch) on `main`; pushes and pull requests no longer trigger it. When started, it
  publishes a release if the metainfo version (read from `data/io.github.jonkellyrice.LinuxCommandCenter.metainfo.xml`)
  is higher than the latest tag; this fork has no tags, so a first run would publish `v0.1.0`. It runs
  no tests; a test workflow is a later decision.
