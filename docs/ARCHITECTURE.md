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
                 service (the only way to run anything), audit (append-only log)
lcc/operations/  one module per category; pure parse/build functions + thin runners
lcc/backends/    exec (allowlisted programs), dbus (read-only client), procfs (/proc, /sys)
lcc/platform/    os-release and hardware detection; the Context passed to runners
```

## Rules the code enforces

1. **Trusted catalogue.** Operations are Python objects in `lcc/operations`. Nothing loaded from a
   file can add an operation, raise its privileges or lower its risk class.
2. **Risk ceiling.** `lcc/core/service.py: MAX_ENABLED_RISK = READ_ONLY`. The service refuses
   anything above it, before any code of the operation runs. Raising it is a reviewed change in a
   later phase, never a setting. (`tests/core/test_service.py`)
3. **Typed parameters.** Unknown keys, wrong types, out-of-range numbers, option-like values
   (`-x`), path characters and shell metacharacters are rejected. (`tests/core/test_params.py`)
4. **No shell.** `lcc/backends/exec.py` runs only programs on its allowlist, from fixed absolute
   paths that must be root-owned and not group/world-writable. It passes argument lists directly,
   with a rebuilt environment, a time limit and an output cap. (`tests/backends/test_exec.py`)
5. **Honest results.** Every outcome is OK, Warning, Failed, Not supported or Unknown. Missing
   tools or services report "Not supported", never "healthy".
6. **Audit.** Every run and refusal is appended to
   `~/.local/state/linux-command-center/audit.jsonl`.

## Privileged work (later phases)

No root helper exists. Phases 3–4 are planned as clients of the system services that already
check Polkit on every call (rpm-ostreed, Flatpak, UDisks2, systemd, NetworkManager). A custom
helper is only considered if an operation has no such service, and it gets its own review.

## Gamepad

Ported from yafti-gtk (Phase 1b). SDL3 is loaded from the system library and only reads button and
stick state. Input is polled only while the main window is the active window and no modal dialog
or popup is open; after any focus change a button must be released before it counts again.
Commands only move focus, switch category, focus or clear search, or press a focused **Run**
button, so a gamepad can do nothing the mouse cannot, and every run still goes through
`OperationService`. Without SDL3 the app runs normally without gamepad support.

| Button | Action |
|---|---|
| D-pad / left stick up, down | Move between Run buttons (up from the first goes to search) |
| A (✕) | Run the focused operation |
| B (○) | Clear the search; if empty, go to the category list |
| X (▢) | Search |
| LB / RB | Previous / next category |

## Open decisions

- **R1 – Distribution.** Flatpak gives a fully graphical install and updates. But its sandbox
  hides host processes and `nvidia-smi`, and `/run/udev` (needed by `lsblk`). Decide at the end of
  Phase 1, with measurements.
- **CI.** The inherited `.github/workflows/create-release.yml` runs only when started by hand
  (workflow_dispatch) on `main`; pushes and pull requests no longer trigger it. When started, it
  publishes a release if the metainfo version (read from `data/io.github.jonkellyrice.LinuxCommandCenter.metainfo.xml`)
  is higher than the latest tag; this fork has no tags, so a first run would publish `v0.1.0`. It runs
  no tests; a test workflow is a later decision.
