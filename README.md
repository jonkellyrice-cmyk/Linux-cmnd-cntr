# Linux Command Center

A graphical, safety-first command center for Linux. You choose **what you want to know or do**
("Show Storage Devices", "What's Using My Computer?"), not which command to type. Every operation
has a plain-English explanation, a safety label, and results shown as readable tables, gauges and
summaries. The commands used are available under **Technical details**, but you never need them.

The reference platform is **Bazzite (KDE Plasma, NVIDIA)**. Phase 6 added support for Fedora Atomic,
Fedora, Ubuntu and Debian (see “Supported systems”).

> **Status: Phases 0–7 and packaging built; not yet tested on a real Bazzite system. Read-only by
> default.** Started normally, this version only *looks* at your
> computer. Maintenance (apps, system update and rollback) and Advanced Mode (system services) are
> chosen with the **Mode** button at the top, which restarts the app in that mode (or with
> `--enable-maintenance` / `--advanced`). Every change is previewed and confirmed first,
> and the system asks for permission itself. Phases 3 and 4 have **not yet been tested on a real
> system or a Bazzite VM**: do not use these switches outside a test VM until that test has passed.
> Phase 5 added the safeguards for destructive operations but **no destructive operation**: there is
> none in the app, and none can be turned on without a reviewed code change. See `docs/ROADMAP.md`.

## What it can show

| Category | Operations |
|---|---|
| Storage | Show Storage Devices · Check Free Space · Check Drive Health · Show Mounted Drives |
| Hardware | Identify Processor · Show Memory Usage · Show Temperatures · Show USB Devices |
| Graphics | Identify Graphics Cards · NVIDIA Driver & GPU Status |
| Processes | Show Running Programs · What's Using My Computer? |
| Network | Show Network Adapters · Show IP Addresses · Show DNS Settings · Check Internet Connection |
| System | About This Computer · Show Uptime · Show System Versions · Show Recent Warnings · Show Failed Services · Show Logs for a Service |
| Software | Show Installed Apps · Check for Updates · Show App Details · Check for System Package Updates |
| Advanced (Phase 4, Advanced Mode only) | Start a Service · Stop a Service · Restart a Service · Start a Service at Startup · Don't Start a Service at Startup |
| Maintenance (Phase 3, off by default) | Update Apps · Install an App · Remove an App · Update the System · Roll Back the System · Clean Up Package Lists |

"Show Logs for a Service" and "Show App Details" let you pick the service or app from a list the
app reads from your computer.

## Finding and keeping things

- **Search** (Ctrl+K) looks through every operation by name, description and keywords.
- **Compact list** (on by default) shows one line per operation, with an icon, under a heading per
  category; point at one to read what it does. Turn it off to show every description.
- **Favourites:** press ☆ on any operation; it then appears under *Favourites* in the sidebar.
- **Recent** lists the last 10 operations you ran, newest first.
- **Copy** and **Export…** above a result copy it as text or save it as Markdown, JSON or CSV
  (for spreadsheets).

Favourites and recents are kept in `~/.config/linux-command-center/prefs.json`.

"Check for Updates" contacts the internet to look for app updates; it installs nothing.

## Terminal Commands

The **Terminal Commands** button (beside Self-Test) lists ready-made commands, such as updating
this app. Each one has **Run in Terminal**, which opens a terminal window (Konsole, or Ptyxis)
that shows the command, runs it and stays open until you press Enter, and **Copy**, to paste it
yourself. A command that needs something specific shows a form: each field offers known choices
in a drop-down and also accepts typed text, and the line below shows exactly what will run.
Anything typed into a field is inserted as one plain value, never as more commands. Commands
marked “may ask for your password” ask in the terminal (`sudo`) or in the system's own password
dialog; the app itself never sees your password and never runs as administrator.

The list: update everything (Bazzite's `ujust update`), update Linux Command Center, update firmware
(`fwupdmgr`), Bazzite's helpers menu (`ujust pick`), keep this system version (pin it so updates
never remove it), restart into the BIOS/UEFI setup (asks you to press Enter first), open the app
from the terminal, remove it, and download the repository again.

## My Apps

The **My Apps** button opens your own small apps, made for this computer. The first is **Desk
Clock**: a borderless clock you drag anywhere and resize from its corner, with styles, colours,
fonts, 12/24-hour time and the date. Right-click it for **Alarms and timers**: alarms (with a label,
repeat days and snooze), timers (quick presets or any length), countdowns to a time of day, and a
stopwatch with laps. Each can warn out loud at an interval you choose (every 15 minutes by default,
or off), the whole time it runs, and running ones show under the time. The clock itself only speaks
when asked; it can also ring the hour like Big Ben (the Westminster tune and one strike per hour; off
by default). A speaker button turns all sound on or off. The voice (espeak-ng) is packed inside
the app, so it works offline. A KDE window rule keeps it on top of other windows and reopens it where
you left it; change that in System Settings → Window Management → Window Rules.

The apps are written in C++ with Qt and QML, built with CMake, and installed as Flatpaks for your
user by `packaging/build-apps.sh` (no password). **Update Linux Command Center** runs it after the
installer; **Build my apps** (in My Apps, or in Terminal Commands) runs only that. The first build
downloads KDE's runtime and build kit from Flathub, about 1–2 GB, once; later builds skip apps that
did not change. Each app's sandbox gets only a window, the graphics card and sound: no network and
no files. The source is in `apps/` (`apps/common` holds the pieces the apps share).

## Safety model

Operations are classified from 0 (read-only) to 4 (destructive). The classification lives in the
application's own code, never in a configuration file, and is enforced by the operation service,
not by hiding buttons. Programs are run from fixed, root-owned paths with argument lists. No shell
is ever used, so nothing typed into the app can become a command. See
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Self-Test (Phase 7)

Press **Self-Test** (next to the search box at the top of the window) or **Ctrl+T**. It starts at
once and runs every check in order, with a progress bar: the app itself, its connections to the
system (system bus, Polkit, the programs it uses, gamepad support), every read-only operation, the
preview of every operation that could change something, and the safety rules. When it finishes,
press **Copy report** and paste it anywhere. The report is Markdown: a one-line verdict, the counts,
a table per section with the time each check took, then each problem with the reason and the
program's own output, and the slowest checks.

It changes nothing: changing operations are only previewed (it does go online, to look for updates
and read the Flathub catalogue). The report leaves out programs' ordinary output, and hides your
user name, your account's real name, home folder, computer name, network and search domains,
network addresses, disk serials, drive and machine IDs. The checks that run an operation or a
preview are noted in the app's activity log; the checks of libraries, the system bus and programs
are not. Each finished report is also saved,
readable only by you, to `~/.local/state/linux-command-center/self-tests/`. From a terminal:
`python3 -m lcc --self-test` prints the report (exit code 0 if nothing failed, 1 if something did,
2 if the self-test itself crashed).

It cannot check what only a person can: the Polkit password prompts, and actually running a change.
The report lists these at the end.

## Maintenance (Phase 3)

```
python3 -m lcc --enable-maintenance
```

Or choose **Mode → Maintenance** at the top of the window (or right-click the app in the menu and
choose “Open with Maintenance On”). The app asks first, then restarts in that mode; it always
starts read-only otherwise.

Without it, maintenance cards are shown but their buttons are off, and the operation
service refuses them anyway. With it:

- **Low-risk** operations (Clean Up Package Lists) run when you press Run, and the result ends
  with a receipt: what ran, when, the outcome and how to undo it.
- **Moderate** operations (everything else) show a **Preview…** button. The preview only reads;
  it shows exactly what would change. A confirmation window then shows the preview, what it
  changes, whether it can be undone, and a reminder that the system may ask for permission.
  **Cancel** has the focus, so pressing Enter or A by accident changes nothing.
- The system asks for permission in **its own window** (Polkit) when a change needs it. The app
  never asks for or sees your password, and never runs as administrator.
- If anything changed between the preview and your confirmation (for example a new update
  arrived), nothing is done and you are asked to preview again. A preview is valid for 10
  minutes and only once.
- A system update installs the new version beside the current one; nothing changes until you
  restart, and the old version stays available (“Roll Back the System”, or the startup menu).
- Removing an app keeps your files and settings for it.

Long operations can take several minutes. There is no progress bar or Cancel button yet.

## Supported systems (Phase 6)

| System | System updates | Status |
|---|---|---|
| **Bazzite** (reference) | “Update the System” / “Roll Back the System” (rpm-ostree, can roll back) | Built; not yet run on a real system |
| Fedora Atomic (Silverblue, Kinoite, …) | Same as Bazzite | Built; never run |
| Fedora | “Check for System Package Updates” (PackageKit, read-only). Install updates with the system's own updater | Built; never run |
| Ubuntu, Debian and systems based on them | Same as Fedora; needs `pkcon` (package `packagekit-tools`) | Built; never run |
| Anything else | None; read-only operations and Flatpak apps still work | — |

The app works out which family it is on by itself (shown under **About This Computer**). An update
operation that does not apply to this computer says so and points to the one that does; it never
runs. Installing package updates from this app is not offered yet: PackageKit's command-line client
cannot show packages it would remove or let the system ask for permission (see
`docs/ARCHITECTURE.md`, rule 16). Flatpak app operations are the same everywhere Flatpak is installed. Ubuntu's snaps are not
managed.

## Advanced Mode (Phase 4)

```
python3 -m lcc --advanced
```

Or choose **Mode → Advanced** (or “Open in Advanced Mode” from the app's menu entry).

Advanced Mode includes maintenance and adds **high-risk** operations: starting, stopping and
restarting a system service, and choosing whether it starts at startup. A red banner shows while
it is on. Each change works like maintenance (preview, confirmation, the system's own permission
prompt, a receipt), and the confirmation also asks you to tick “I understand…” before it can go
ahead.

Limits that cannot be switched off:

- One service at a time, chosen from a list. Only plain `.service` units.
- Services the desktop, logins, permissions, updates or systemd itself need (for example D-Bus,
  Polkit, the login manager, `systemd-*`, rpm-ostree, bootc, uupd) are never offered and are
  refused if asked for, under any of their names. So is a change that systemd would carry over to
  one of them (for example stopping a service the login manager depends on).
- Turning on remote login (`sshd`), or stopping the firewall (`firewalld`) or NetworkManager, is
  allowed but the preview shows a stronger warning first.
- No masking, no user services, no reboot or power actions, nothing that acts on many services.
- Destructive operations (risk level 4) do not exist and are refused.

## Destructive operations (Phase 5: safeguards only)

None exist, and no switch turns them on. Phase 5 built what one would have to pass, so that each can
later be added and approved on its own, after testing on throwaway loop devices in a VM:

- the owner's approval, written in the code for that one operation (the list ships empty);
- a preview less than 2 minutes old;
- typing an exact phrase taken from the target (for example a disk's name and size);
- a check that the target has not changed, before and after the password prompt;
- a fresh administrator password every time, never remembered, through the app's own Polkit action.
  Its policy file is not installed yet, so even an approved operation would be refused.

With a gamepad alone, a destructive confirmation can only be cancelled: the phrase must be typed.

Starting a service at startup takes effect at the next startup; the app does not reload systemd.

## Installing

**For now (stopgap):** from a copy of this repository, run

```
sudo ./packaging/install.sh
```

It installs the app into `/usr/local` (on Bazzite this survives updates and needs no reboot) and
adds it to the app menu. Its libraries (Qt's core modules from PySide6, psutil, jeepney) are the
exact versions in `packaging/requirements.lock`, downloaded from PyPI and checked against the hashes
there; nothing is built from source except the app itself. The code goes into a root-owned folder,
`/usr/local/lib/linux-command-center`, so no ordinary user can change it. Run it again to update;
if an update fails, the copy you had keeps working. After the first install you can update from the
app: **Terminal Commands → Update Linux Command Center → Run in Terminal**. It opens a terminal that
runs the same `git pull` and installer, and asks for your password there. `sudo ./packaging/uninstall.sh` removes it and
keeps your settings.

- Use plain `sudo`, not `sudo -E` (the installer also tells pip to ignore your settings).
- Run it again after a system upgrade that changes Python's version (for example a Fedora version
  upgrade). Until then the app says so when you start it from a terminal; from the app menu it
  simply does not open.
- It refuses a checkout that contains symbolic links, and does not write into your checkout.

**Later (RPM):** an RPM package (`packaging/rpm/linux-command-center.spec`) for Fedora, Fedora
Atomic and Bazzite, to be published on COPR. It is not published yet. Once it is, on Bazzite:

```
sudo curl -o /etc/yum.repos.d/linux-command-center.repo <the COPR repository's .repo link>
rpm-ostree install linux-command-center
systemctl reboot
```

Updates then come with system updates. Remove the stopgap install first (`uninstall.sh`); the
installer refuses to run next to the package. Neither installs the Polkit policy for destructive
operations (there are none).

**Building the RPM:** `make -f .copr/Makefile srpm outdir=out && rpmbuild --rebuild out/*.src.rpm`
on Fedora, or start the *Build RPM* workflow on GitHub (it runs only when started by hand, builds on
the newest Fedora release and Fedora 44, installs the package in a throwaway container, runs its self-test, and keeps the
RPM as a download on the run's page; it publishes no release and uploads nothing to COPR. On a
public repository anyone signed in to GitHub can download that file).

## Running from source (development)

Requires Python 3.11+, PySide6, psutil and jeepney.

```
python3 -m pip install --user PySide6 psutil jeepney
python3 -m lcc
```

## Tests

```
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -t . -v
```

Parsers are tested against hand-written samples in `tests/fixtures/` that follow each tool's
documented output format. They are not yet captured from a real Bazzite machine.

## Look

The app follows your Plasma theme: colours with the accent, fonts and icons. Installed as the RPM
it uses KDE's own Breeze style; installed with the stopgap installer it uses Qt's Fusion style
with Plasma's colours, which is close but not identical. After changing the Plasma theme, start the
app again.

## Gamepad

A gamepad works too: the D-pad or left stick moves between operations, D-pad left/right
changes a choice in a list, A (✕) runs one, X (▢) searches, Y (△) adds or removes a favourite,
B (○) goes back, and LB/RB switch category. Up from the search box reaches **Self-Test**; in
the Self-Test window the D-pad moves between Stop, Close and Copy report, A presses one and B
closes it. It needs the SDL3 library; without it the app simply runs without gamepad support.
With Steam running, Steam's virtual controller may be seen as well as the real one; both move
the same focus. The app asks SDL not to change controller lights. Saving an export needs a mouse or keyboard (the file
dialog does not take gamepad input).

See [`docs/accessibility.md`](docs/accessibility.md) for keyboard use and what has been checked.

## Origin

This repository is a fork of [ublue-os/yafti-gtk](https://github.com/ublue-os/yafti-gtk)
(GPL-3.0), the "Bazzite Portal" by the Universal Blue contributors. Its gamepad handling was
carried over into `lcc/input/`; the original application has been removed. Linux Command Center
is not affiliated with or endorsed by Universal Blue or Bazzite.

## License

GPL-3.0-only, as inherited from yafti-gtk. See `LICENSE`.
