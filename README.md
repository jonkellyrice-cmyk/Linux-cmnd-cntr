# Linux Command Center

A graphical, safety-first command center for Linux. You choose **what you want to know or do**
("Show Storage Devices", "What's Using My Computer?"), not which command to type. Every operation
has a plain-English explanation, a safety label, and results shown as readable tables, gauges and
summaries. The commands used are available under **Technical details**, but you never need them.

The first target is **Bazzite (KDE Plasma, NVIDIA)**; other distributions come later.

> **Status: Phase 2, read-only.** This version only *looks* at your computer. It cannot install,
> remove, change or delete anything. The operation service refuses every operation above
> "Read-only", and a test checks that.

## What it can show

| Category | Operations |
|---|---|
| Storage | Show Storage Devices · Check Free Space · Check Drive Health · Show Mounted Drives |
| Hardware | Identify Processor · Show Memory Usage · Show Temperatures · Show USB Devices |
| Graphics | Identify Graphics Cards · NVIDIA Driver & GPU Status |
| Processes | Show Running Programs · What's Using My Computer? |
| Network | Show Network Adapters · Show IP Addresses · Show DNS Settings · Check Internet Connection |
| System | About This Computer · Show Uptime · Show System Versions · Show Recent Warnings · Show Failed Services · Show Logs for a Service |
| Software | Show Installed Apps · Check for Updates · Show App Details |

"Show Logs for a Service" and "Show App Details" let you pick the service or app from a list the
app reads from your computer.

## Finding and keeping things

- **Search** (Ctrl+K) looks through every operation by name, description and keywords.
- **Favourites:** press ☆ on any operation; it then appears under *Favourites* in the sidebar.
- **Recent** lists the last 10 operations you ran, newest first.
- **Copy** and **Export…** above a result copy it as text or save it as Markdown, JSON or CSV
  (for spreadsheets).

Favourites and recents are kept in `~/.config/linux-command-center/prefs.json`.

"Check for Updates" contacts the internet to look for app updates; it installs nothing.

## Safety model

Operations are classified from 0 (read-only) to 4 (destructive). The classification lives in the
application's own code, never in a configuration file, and is enforced by the operation service,
not by hiding buttons. Programs are run from fixed, root-owned paths with argument lists. No shell
is ever used, so nothing typed into the app can become a command. See
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Running from source (development)

Requires Python 3.11+, PySide6, psutil and jeepney.

```
python3 -m pip install --user PySide6 psutil jeepney
python3 -m lcc
```

A terminal-free installer (Flatpak or another format) is still an open decision; see
`docs/ARCHITECTURE.md`, decision R1.

## Tests

```
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -t . -v
```

Parsers are tested against hand-written samples in `tests/fixtures/` that follow each tool's
documented output format. They are not yet captured from a real Bazzite machine.

## Gamepad

A gamepad works too: the D-pad or left stick moves between operations, D-pad left/right
changes a choice in a list, A (✕) runs one, X (▢) searches, Y (△) adds or removes a favourite,
B (○) goes back, and LB/RB switch category. It needs the SDL3 library; without it the app
simply runs without gamepad support. Saving an export needs a mouse or keyboard (the file
dialog does not take gamepad input).

See [`docs/accessibility.md`](docs/accessibility.md) for keyboard use and what has been checked.

## Origin

This repository is a fork of [ublue-os/yafti-gtk](https://github.com/ublue-os/yafti-gtk)
(GPL-3.0), the "Bazzite Portal" by the Universal Blue contributors. Its gamepad handling was
carried over into `lcc/input/`; the original application has been removed. Linux Command Center
is not affiliated with or endorsed by Universal Blue or Bazzite.

## License

GPL-3.0-only, as inherited from yafti-gtk. See `LICENSE`.
