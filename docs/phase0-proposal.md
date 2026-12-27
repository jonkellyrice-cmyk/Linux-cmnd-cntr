# Linux Command Center — Phase 0: Intake, Architecture and Roadmap

> Historical record (Phase 0, 2026-12-18): later phases built some of this under other names and
> paths. `docs/ARCHITECTURE.md` and `docs/ROADMAP.md` describe the code as it is.

Status: **proposal, awaiting owner approval.** Nothing here is implemented.
Date: 2026-12-18

---

## 1. Repository intake findings (verified)

| Item | Finding |
|---|---|
| Repository | `jonkellyrice-cmyk/Linux-cmnd-cntr` (GitHub reports it as a fork of `ublue-os/yafti-gtk`) |
| Default branch | `main` |
| HEAD | `f26443c` ("Merge pull request #28 … focused-controller-polling") |
| Divergence from upstream | **0 commits ahead, 0 behind** upstream `main`. The fork is an unmodified copy. |
| Working branch | `claude/youthful-newton-0o2txt`, also at `f26443c` |
| License | **GPL-3.0-only** (LICENSE text; `project_license` in metainfo). All derived work must stay GPL-3.0 and keep attribution. |
| Size | One application file, `yafti_gtk.py` (1,430 lines); two test files; desktop file; AppStream metainfo; one CI workflow |
| Language / UI | Python 3, PyGObject, **GTK4**. libadwaita is loaded only when the desktop is *not* KDE. |
| Dependencies | PyGObject, PyYAML; SDL3 (optional, via `ctypes`) for gamepad input |
| Baseline tests | `python3 -m unittest discover -s tests` → **46 passed** (controller/input logic, fully mocked). `tests/gtk_scroll_smoke.py` **not run**: PyGObject is broken in this container. No test touches command execution or security. |
| Action catalogue | **Not in this repository.** The app reads a YAML file given on the command line (`/usr/share/yafti/yafti.yml` on Bazzite), which ships in the Bazzite image, not here. |
| Identity / branding | App ID `io.github.ublue_os.yafti_gtk`, name "Bazzite Portal", developer `io.github.ublue_os`. These belong to Universal Blue and must be replaced. |
| CI | `.github/workflows/create-release.yml` runs on every push. On push to `main` it **creates a GitHub release** whenever the metainfo version goes up. It would fire on this fork too. |

### How the inherited app actually works

1. It loads a YAML file of "screens" with "actions".
2. Each action carries a **free-form shell string** (`script`), and optionally a `status_script` plus `options`, each with its own shell string.
3. One-shot actions run `xdg-terminal-exec -- bash --noprofile --norc -lc "<script>"`. They **open a terminal window** and run the string there.
4. Status checks run `bash -lc "<status_script>"` headlessly, with a timeout. The first line of output becomes a status token that highlights a button.
5. Privilege is not handled at all. Scripts (mostly `ujust …` recipes) call `sudo`/`pkexec` themselves, inside the terminal.
6. Results are whatever the terminal prints. There is no structured output, preview, risk level or receipt.

### Suitability assessment

The inherited app is a **launcher of arbitrary shell strings into a terminal**. That is the exact model the brief rules out:

- Whoever controls the YAML can run any command. The "macro" is an unvalidated shell string.
- The user still sees and must read a terminal.
- There is no backend, no authorization layer, no risk model and no result model.
- Risk metadata could not be enforced even if added, because the frontend would hold it.

**What is worth keeping:**
- The **gamepad layer** (`ControllerInput`, `SDLGamepad`, the polling logic in `ControllerDriver`, and its 46 tests). It is well built and mostly toolkit-independent. This is useful on a Bazzite gaming desktop.
- Small ideas: searchable categories, a background status probe with a timeout, autostart toggle, accent-colour lookup through the XDG portal.
- Git history and attribution, as the GPL requires.

**What should not be kept:** the YAML-of-shell-strings model, terminal launching, and the single-file window class.

**Conclusion:** I recommend a **new application built inside this fork**, not an extension of `yafti_gtk.py`. Upstream history and the LICENSE stay. The old file is retired in the same pull request that delivers Phase 1, not before, so the repository always runs.

---

## 2. Recommended architecture

### 2.1 Toolkit: GTK4 vs Qt

| | GTK4 (keep) | Qt 6 Widgets (PySide6) | Kirigami (QML) |
|---|---|---|---|
| Looks native on KDE Plasma | Partly (Breeze-GTK theme, GTK dialogs) | **Yes** (Breeze style, KDE colour schemes, file dialogs) | Yes |
| Windows-familiar layout (sidebar, tables, trees, toolbars, menus) | Fair; GNOME HIG pushes away from dense tables | **Strongest**; closest to Control Panel and Task Manager | Built for convergent/mobile; dense tables are awkward |
| Accessibility, high DPI, keyboard navigation | Good | **Good and mature** | Good |
| Python maturity | Good | **Good** (official Qt binding) | Weaker; Kirigami from PySide6 depends on matching Qt/Kirigami builds |
| Reuse from upstream | GTK window code (which we are replacing anyway) | Gamepad layer only | Gamepad layer only |
| Cost to switch | None | Moderate; nothing to port except the gamepad layer | Highest |

**Recommendation: Python + PySide6 (Qt 6 Widgets).** The target desktop is KDE Plasma and the owner wants a Windows-like feel. Little GTK code would survive anyway. Kirigami is not worth the build risk for a dense administration app.

### 2.2 Layers (dependencies point downward only)

```
 ┌──────────────────────────────────────────────┐
 │ ui/        Qt window, catalogue, result views │  unprivileged; no subprocess, no D-Bus
 └───────────────────────┬──────────────────────┘
                         │ calls OperationService only
 ┌───────────────────────▼──────────────────────┐
 │ core/service   OperationService: look up op,  │  the only way to run an operation;
 │                validate params, enforce policy,│  enforces risk and confirmation
 │                run, time out, audit            │
 ├────────────────────────────────────────────────┤
 │ core/registry  typed Operation definitions     │  trusted code, not editable config
 │ core/model     ResultTable, Status, Receipt…   │
 ├────────────────────────────────────────────────┤
 │ backends/      dbus.py  exec.py  procfs.py …   │  the only modules that touch the OS
 ├────────────────────────────────────────────────┤
 │ platform/      bazzite.py (detects distro and  │  says which operations are supported
 │                what is installed)              │
 └────────────────────────────────────────────────┘
        Privileged work (Phase 3+) goes through EXISTING system services
        that already check Polkit: rpm-ostreed, Flatpak system helper,
        UDisks2, systemd, NetworkManager.
```

Key rule: **the UI never holds or decides security.** It asks `OperationService` to run an operation ID with parameters. The service applies the risk class and confirmation rules from trusted code. Polkit or the kernel make the final decision.

### 2.3 Use existing privileged services; no custom root helper at first

Bazzite already ships system D-Bus services that do privileged work and check Polkit on every call:

| Need | Existing service | Polkit-gated |
|---|---|---|
| OS updates, deployments, rollback | `org.projectatomic.rpmostree1` (rpm-ostreed) | yes |
| System Flatpak install/remove | Flatpak system helper (libflatpak) | yes |
| Disks, partitions, SMART/NVMe health, format | `org.freedesktop.UDisks2` | yes |
| Services start/stop/restart | `org.freedesktop.systemd1` | yes |
| Networking | `org.freedesktop.NetworkManager` | yes |

Through Phase 4 the app can be **an ordinary user process that is a D-Bus client of these services.** It never runs as root and never ships its own root helper. This removes the largest risk in the brief: an over-broad privileged command runner.

A custom helper (a small system D-Bus service with its own Polkit action IDs) is only proposed if a needed operation has no existing service. It would be designed and reviewed on its own, in Phase 4.

### 2.4 Graphical install and updates on Bazzite

Bazzite's `/usr` is read-only, and adding system packages means layering and rebooting. Options:

| Option | Fully graphical? | Notes |
|---|---|---|
| **Flatpak** (Bazaar / Discover; own remote or Flathub later) | **Yes**: install, update and remove from the store | Sandboxed. Needs narrow holes: `--system-talk-name` for the five services above, read-only access to the journal. Host process list and `nvidia-smi` are not visible from inside the sandbox (see risks). |
| RPM layered with rpm-ostree | No (terminal or extra tooling, plus reboot) | Full host view, but fails the "no terminal" requirement |
| Into the Bazzite image upstream | Yes, but not in our control | A long-term possibility only |

**Recommendation: Flatpak as the shipping format**, with a curated permission list. For development, run from source. Open question R1 below covers the host-visibility gap.

---

## 3. Security and authorization design

1. **No shell anywhere.** Every external program is run as `argv` list, `shell=False`, with an absolute, allowlisted path, a scrubbed environment (`PATH`, `LANG=C`, no `LD_*`), a timeout and output-size caps.
2. **Typed parameters only.** Each operation declares a parameter schema (enum, int range, regex-checked identifiers such as Flatpak refs or unit names, or object references taken from a fresh enumeration such as a UDisks object path). Free text is never passed through as an argument. Values that start with `-` are rejected where an option could be injected.
3. **Risk class is in trusted code.** It lives in the Python registry, not in YAML or user config. Imported presets (Phase 2+) may only *reference* operation IDs with fixed parameters. They cannot add operations, raise privilege or lower a risk class.
4. **Authorization is Polkit.** The app never asks for, stores or forwards a password. Level 2–3 operations rely on the target service's Polkit check. Level 4 operations request **interactive, non-cached** authorization (`auth_admin`, not `auth_admin_keep`) where the service allows it.
5. **App-level gates add friction; they are not security.**
   - Advanced Mode (Level 3): off by default, turned on per session, expires after 15 minutes or on window close, covers named categories only.
   - Destructive Mode (Level 4): a separate switch, and a per-operation typed confirmation (e.g. type the last 4 characters of the drive serial).
   - Both are checked inside `OperationService`, not only by disabling buttons.
   - An optional "advanced passphrase" (stored only as an Argon2 hash in user config) is offered as extra friction. It is documented as **not** a security boundary.
6. **Revalidate before execution.** Target identity is re-read immediately before running (for disks: serial, size, and not mounted / not the system disk). Execution is refused if anything has changed since the preview.
7. **Audit.** An append-only JSON-lines log in user data records operation ID, parameters, time, outcome and receipt. Secrets are never logged.
8. **No privilege in the GUI process,** no `pkexec`-wrapped scripts and no Docker-style escape hatches.

---

## 4. Operation registry design

```python
@dataclass(frozen=True)
class Operation:
    id: str                    # stable, e.g. "storage.list_devices"
    title: str                 # "Show Storage Devices"
    category: Category
    summary: str               # plain-English explanation
    risk: RiskLevel            # 0..4, enforced by OperationService
    effects: tuple[Effect, ...]        # e.g. READS_HARDWARE_INFO, MODIFIES_PACKAGES
    params: ParamSchema        # typed, validated before anything runs
    platforms: PlatformPredicate       # e.g. requires rpm-ostree, requires NVIDIA driver
    backend: Backend           # DBusCall | ExecSpec(argv template) | ProcFsRead
    parse: Callable[[RawOutput], Result]   # → structured result
    preview: Callable | None   # levels ≥2: what will change
    timeout_s: int
    cancellable: bool
    reversible: Reversibility  # NONE | UNDO | ROLLBACK_AVAILABLE, only when proven
    technical_detail: str      # shown under "Technical details" (e.g. the argv)
```

- **Result model:** `Result(status ∈ {OK, WARNING, FAILED, UNSUPPORTED, UNKNOWN}, summary, sections=[Table | KeyValue | Gauge | LogList], raw=…)`. The UI draws any result from this one model.
- **Registry:** `register()` checks at import time that IDs are unique, that levels ≥2 have a preview, and that every `ExecSpec` path is in the allowlist. A test checks the same.
- **Status values are honest:** `UNKNOWN` and `UNSUPPORTED` are first-class results, never turned into "healthy".

---

## 5. GUI design and navigation

```
┌───────────────────────────────────────────────────────────────────┐
│ Linux Command Center              [ Search operations…        ]  ⚙│
├──────────────┬────────────────────────────────────────────────────┤
│ ★ Favorites  │  Storage                                           │
│ ⏱ Recent     │  ┌────────────────────────┐ ┌───────────────────┐  │
│ ───────────  │  │ Show Storage Devices   │ │ Check Free Space  │  │
│ 🖴 Storage    │  │ Lists drives, sizes,   │ │ …                 │  │
│ 🖥 Hardware   │  │ partitions. Read-only. │ │                   │  │
│ 🎮 Graphics   │  │ [Read-only]    [Run ▶] │ │ [Read-only] [Run] │  │
│ ⚙ Processes  │  └────────────────────────┘ └───────────────────┘  │
│ 🌐 Network    │ ─────────────────────────────────────────────────  │
│ 📦 Software   │  Result: Show Storage Devices      ● OK  12:04     │
│ 🧾 System     │  ┌ Drive ─────────┬ Size ─┬ Health ┬ Mounted ┐   │
│ 🔧 Maintenance│  │ Samsung 980 Pro │ 1 TB  │ Good   │ /, /var │   │
│ ───────────  │  └─────────────────┴───────┴────────┴─────────┘   │
│ 🔒 Advanced   │  ▸ Technical details                               │
└──────────────┴────────────────────────────────────────────────────┘
```

- Left sidebar of categories; operation cards; one results pane with table, key/value, gauge and log views; collapsible **Technical details** (argv or D-Bus call plus raw output).
- Risk badge colours: grey for read-only, blue for low, amber for moderate, red for high; Destructive is shown only when enabled.
- Confirmation dialog for Level ≥2: preview, consequences, reversibility, required permission.
- Keyboard: Ctrl+K search, full Tab order, accessible names on every control. Gamepad navigation is reused from upstream.
- Light and dark themes follow Plasma automatically through Qt and Breeze.

---

## 6. Initial read-only macro catalogue (Phase 1)

All Level 0. All produce structured results.

| ID | Title | Source |
|---|---|---|
| `storage.list_devices` | Show Storage Devices | UDisks2 (fallback `lsblk --json`) |
| `storage.free_space` | Check Free Space | `statvfs` on mounted filesystems |
| `storage.health` | Check Drive Health | UDisks2 ATA SMART / NVMe health; `UNSUPPORTED` when absent |
| `storage.mounts` | Show Mounted Drives | `/proc/self/mountinfo` |
| `hardware.cpu` | Identify Processor | `/proc/cpuinfo`, `lscpu --json` |
| `hardware.memory` | Show Memory Usage | `/proc/meminfo` |
| `hardware.temperatures` | Show Temperatures | `/sys/class/hwmon` |
| `hardware.usb` | Show USB Devices | `/sys/bus/usb/devices` |
| `gpu.list` | Identify Graphics Cards | `/sys/class/drm` + PCI IDs |
| `gpu.nvidia_status` | NVIDIA Driver & GPU Status | `nvidia-smi --query-gpu=… --format=csv` (fixed argv); `UNSUPPORTED` without NVIDIA |
| `process.list` | Show Running Applications | `/proc` (psutil) |
| `process.top` | What's Using My Computer? | `/proc`, sorted by CPU and memory |
| `network.adapters` | Show Network Adapters | NetworkManager D-Bus |
| `network.ip` | Show IP Addresses | NetworkManager D-Bus |
| `network.dns` | Show DNS Settings | NetworkManager / systemd-resolved D-Bus |
| `network.connectivity` | Test Internet Connection | NetworkManager `CheckConnectivity` |
| `system.about` | About This Computer | `/etc/os-release`, `uname`, hostnamed D-Bus |
| `system.uptime` | Show Uptime | `/proc/uptime` |
| `system.deployments` | Show System Versions (Deployments) | rpm-ostreed D-Bus (read) |
| `system.recent_warnings` | Show Recent Warnings | journal, priority ≤ warning, current boot |
| `system.services_failed` | Show Failed Services | systemd1 D-Bus `ListUnits` |
| `software.flatpaks` | Show Installed Apps | libflatpak / `flatpak list --columns` |
| `software.updates_available` | Check for Updates (read-only) | rpm-ostreed cached state + Flatpak remote metadata |

`software.updates_available` makes network requests. It is still Level 0 (no persistent change) but is labelled "contacts the internet".

---

## 7. Phased roadmap

(As approved in Phase 0. Current status, and Phase 7 added later by the owner, are in `docs/ROADMAP.md`.)

| Phase | Deliverable | Exit criteria |
|---|---|---|
| **0** (this) | Intake, architecture, approval | Owner approves |
| **1** Read-only command center | Qt app, registry, service, result model, the 23 macros above; retire `yafti_gtk.py`; new app ID and branding; fix CI release workflow | Unit tests for every parser, validator and policy; injection tests on the exec backend; GUI smoke under Xvfb; manual run on the owner's Bazzite machine |
| **2** Catalogue and usability | Search, favourites, recents, parameterised read-only ops (e.g. "logs for service X" chosen from a list), export results, accessibility pass | Accessibility checklist; keyboard-only and gamepad-only walkthroughs |
| **3** Safe maintenance (L1–2) | Flatpak install/remove, rpm-ostree upgrade/rollback, Flatpak update, cache cleanup; previews, confirmations, receipts | Tested in a Bazzite VM only |
| **4** Privileged administration (L3) | Advanced Mode, service management, scoped operations; custom helper only if justified | Security tests for privilege escalation and policy bypass; separate review |
| **5** Destructive framework (L4) | Framework only: target revalidation, typed confirmation, non-cached auth. **No destructive operation turned on** | Each destructive op later approved one by one; tests only on loop devices in a VM |
| **6** Portability | `platform/` adapters for Fedora Atomic, Fedora, Ubuntu, Debian (apt/PackageKit) | Bazzite stays the reference platform |

---

## 8. Proposed Phase 1 file list

New:
```
pyproject.toml                         package metadata, deps (PySide6, psutil, jeepney)
lcc/__init__.py
lcc/__main__.py                        entry point (thin)
lcc/core/model.py                      RiskLevel, Status, Result, Table, Receipt
lcc/core/params.py                     typed parameter schemas + validators
lcc/core/registry.py                   Operation dataclass, register(), lookup
lcc/core/service.py                    OperationService: validate → policy → run → audit
lcc/core/audit.py                      append-only JSONL log
lcc/backends/exec.py                   allowlisted argv runner (no shell, env scrub, timeout, caps)
lcc/backends/dbus.py                   minimal system/session bus client (jeepney)
lcc/backends/procfs.py                 /proc and /sys readers
lcc/platform/detect.py                 os-release, rpm-ostree, NVIDIA, desktop detection
lcc/operations/storage.py
lcc/operations/hardware.py
lcc/operations/gpu.py
lcc/operations/processes.py
lcc/operations/network.py
lcc/operations/system.py
lcc/operations/software.py
lcc/ui/main_window.py                  sidebar, search, card grid
lcc/ui/operation_card.py
lcc/ui/result_view.py                  table / key-value / gauge / log renderers + technical details
lcc/ui/theme.py
lcc/input/gamepad.py                   ported upstream ControllerInput/SDLGamepad/driver logic
data/io.github.jonkellyrice.LinuxCommandCenter.desktop
data/io.github.jonkellyrice.LinuxCommandCenter.metainfo.xml
data/icons/…
flatpak/io.github.jonkellyrice.LinuxCommandCenter.yml   manifest (built, not published)
tests/core/test_registry.py            unique IDs, risk/preview invariants, allowlist
tests/core/test_params.py              malformed input, injection, traversal
tests/core/test_service.py             policy enforcement, L≥1 refused in Phase 1
tests/backends/test_exec.py            no shell, env scrub, timeout, output caps, path allowlist
tests/operations/test_parsers.py       fixtures from real Bazzite output
tests/fixtures/…                       captured outputs (no personal data)
tests/ui/test_smoke.py                 Xvfb launch, catalogue renders
docs/ARCHITECTURE.md                   this document, finalised
```
Changed: `README.md` (new identity, attribution to yafti-gtk), `.gitignore`, `tests/test_controller.py` (point at `lcc/input/gamepad.py`), `.github/workflows/create-release.yml` (replace with test-only CI; releases manual).
Removed (end of Phase 1, when the new app runs): `yafti_gtk.py`, `io.github.ublue_os.yafti_gtk.*`, `portal.svg`, upstream demo assets, `requirements.txt`, `tests/gtk_scroll_smoke.py`.

Phase 1 guard: `OperationService` **refuses every operation above Level 0**, and a test proves it.

---

## 9. Risks and open decisions

| # | Item | My recommendation |
|---|---|---|
| R1 | **Flatpak hides host processes and `nvidia-smi`.** The usual workaround (`flatpak-spawn --host`) lets the app run any command on the host as the user, which undermines the sandbox. | Phase 1: run from source / unsandboxed for development. Before shipping, choose between (a) Flatpak + a small host-side reader with fixed queries, (b) Flatpak + `flatpak-spawn --host` limited in code to the allowlist (weaker), (c) RPM/sysext (not fully graphical). Decide at the end of Phase 1 with measurements. |
| R2 | Toolkit change GTK → Qt | Approve PySide6 (section 2.1). |
| R3 | Name, app ID, icon | Suggest **"Linux Command Center"**, ID `io.github.jonkellyrice.LinuxCommandCenter`. Must not use Bazzite/Universal Blue branding. |
| R4 | Change path: git PR vs Twig | Linux-cmnd-cntr is registered in Twig, and twig's CLAUDE.md says changes to registered repos go through `twig.workflow`. This repo has no CLAUDE.md of its own. Please say which you want. My default is Twig runs, falling back to a git PR on the working branch. |
| R5 | Release workflow fires on push to `main` | Replace it in Phase 1 with test-only CI. Releases are made by hand only when you say so. |
| R6 | Bazzite's own `ujust` recipes (in the image's `yafti.yml`) are useful but are shell scripts | Don't run them. Re-implement selected ones as typed operations in Phase 3, one by one. |
| R7 | UDisks2 NVMe health interface depends on the UDisks version | Detect at runtime; report `UNSUPPORTED` honestly. |
| R8 | Testing on real hardware | I can only test in this Linux container (no Bazzite, no NVIDIA, no Polkit agent). Parsers will be tested against captured fixtures. Real behaviour needs a run on your machine or a Bazzite VM, and I will label it unverified until then. |
| R9 | Advanced passphrase | Optional extra friction only, never the security boundary. Keep or drop? |

---

## 10. Approval request

Please approve or amend:

1. **Architecture:** a new app in this fork; layered core/backends/UI; client of existing Polkit-gated system services; no custom root helper until Phase 4, and only if justified.
2. **Toolkit:** PySide6 (Qt 6 Widgets).
3. **Phase 1 scope:** the 23 read-only operations and the file list in section 8, with everything above Level 0 refused by the service.
4. **Identity:** the name and app ID in R3.
5. **Change path** (R4) and **CI change** (R5).
6. **Distribution:** decide R1 at the end of Phase 1.
