# Architecture

Approved by the owner on 2026-12-18 (Phase 0). The full intake report and roadmap are in
`docs/phase0-proposal.md` on the `claude/youthful-newton-0o2txt` branch.

## Layers

Dependencies point downward only.

```
lcc/ui/          Qt Widgets (PySide6). Calls OperationService only. No subprocess, no D-Bus.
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

## Open decisions

- **R1 – Distribution.** Flatpak gives a fully graphical install and updates. But its sandbox
  hides host processes and `nvidia-smi`, and `/run/udev` (needed by `lsblk`). Decide at the end of
  Phase 1, with measurements.
- **Phase 1b.** Port the inherited gamepad support (`ControllerInput`, `SDLGamepad`, polling
  driver) into `lcc/input/` and retire `yafti_gtk.py` and its assets.
- **CI.** The inherited `.github/workflows/create-release.yml` creates a GitHub release on every
  push to `main` whose metainfo version (still read from `io.github.ublue_os.yafti_gtk.metainfo.xml`)
  is higher than the latest tag. This fork has no tags yet, so the next push to `main`, including
  merging a pull request, would publish release `v0.2.5`. It runs no tests. Replacing it with a
  test-only workflow, or limiting it to manual runs, is the owner's decision and is not part of
  Phase 1.
