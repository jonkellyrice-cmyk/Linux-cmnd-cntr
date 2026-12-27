# Roadmap and status

Phases 0–6 are from the approved Phase 0 proposal (`docs/phase0-proposal.md` §7). Phase 7 was added
by the owner on 2026-12-18. "Built" means merged with its automated tests passing; it does **not**
mean tested on a real system. No phase has yet been run on Bazzite or in a VM.

| Phase | What | Status | Still open |
|---|---|---|---|
| **0** Intake | Architecture, approval | Done | — |
| **1** Read-only | Qt app, registry, service, 23 read-only operations | Built (#1, #2) | Manual run on the owner's Bazzite machine |
| **2** Catalogue and usability | Search, favourites, recents, list parameters, export, accessibility | Built (#3) | Accessibility checklist; keyboard-only and gamepad-only walkthroughs |
| **3** Safe maintenance (Low–Moderate) | Flatpak and rpm-ostree changes, previews, confirmations, receipts | Built (#4) | Test in a Bazzite VM |
| **4** Privileged administration (High) | Advanced Mode, service management over systemd D-Bus | Built (#5), independently reviewed | Test in a Bazzite VM |
| **5** Destructive framework (Destructive) | Approval list (empty), typed confirmation, 2-minute preview, target recheck, fresh Polkit password. **No destructive operation.** | Built (#6), independently reviewed | Policy file not installed (R1); each future destructive operation approved one by one after loop-device tests in a VM |
| **6** Portability | Platform profiles for Bazzite, Fedora Atomic, Fedora, Ubuntu, Debian; rpm-ostree operations only on image-based systems; read-only PackageKit check on package-based ones | Built (#7), independently reviewed | Never run on any of these systems; `pkcon` output not yet captured; installing package updates not offered (needs PackageKit's D-Bus API with a simulated transaction, after Phase 7); snaps not managed |
| **7** One-button self-test | A Self-Test button (Ctrl+T, or `--self-test`) that runs every check in order, times it, and gives a report to copy; read-only | Built (#8), independently reviewed | Never run on Bazzite or in a VM; the Polkit prompts and real changes are not part of it |
| Packaging (after 7, owner 2026-12-27) | RPM recipe and COPR hook; stopgap `sudo ./packaging/install.sh`; manual-only Fedora build workflow | Built (#9), independently reviewed | RPM never built on Fedora itself (only with Fedora 41's setuptools elsewhere); never installed on Bazzite; not published on COPR (needs the owner's yes); no .deb for Ubuntu and Debian yet |
| Audit (owner 2026-12-27) | Whole-repository audit by three independent reviewers; their findings fixed | Built (this change) | Fixes tested only here, with fakes; the rollback rule, journal access and update checks need a look on a real Bazzite system |

## Phase 7: the self-test

The owner's definition (2026-12-18): "a little one-button press program in this thing itself that I
press, whose job is to run all of the checks and make sure everything works and generate a report
that I can just, like, copy-paste. It should be very easy for me to activate and very easy for me to
find, and very automatic once I initiate it." First described as a safe run of the whole thing, in
the order it needs, in the actual VM, with a report of what works, what does not, and why.

What it runs, in order: the app (libraries, catalogue, activity log); the connections (system bus
and systemd, Polkit, whether the destructive-operation policy is installed, each program the app
uses that this system should have, gamepad support); every read-only operation; the preview and
target check of every Low–High operation that has a preview; and the safety rules (nothing
destructive is switched on; every Moderate and High operation is refused without a confirmation,
and the report says whether the confirmation rule or the session's limit refused it).

What it does not do, and how to check it by hand in a VM with a snapshot:

- run any change, or show a Polkit prompt (KDE desktop and Gaming Mode; whether `auth_admin_keep` is
  reused; the Phase 5 fresh-password check with the policy file installed in the VM only);
- destructive safeguards against loop devices, never a real user disk;
- rpm-ostree vs bootc on Bazzite; whether the protected-unit list is complete.

This replaces the earlier plan for Phase 7 (a full VM run that also tried changes, Polkit prompts
and loop-device safeguards); those items are now the manual list above.

Run it on Bazzite first, then Fedora Atomic, Fedora, Ubuntu and Debian, and paste the reports back:
their `pkcon` and tool output will replace the hand-written fixtures.
