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
| **6** Portability | Platform profiles for Bazzite, Fedora Atomic, Fedora, Ubuntu, Debian; rpm-ostree operations only on image-based systems; read-only PackageKit check on package-based ones | Built (this phase), independently reviewed | Never run on any of these systems; `pkcon` output not yet captured; installing package updates not offered (needs PackageKit's D-Bus API with a simulated transaction, after Phase 7); snaps not managed |
| **7** Full VM test and benchmark run | See below | Not started | — |

## Phase 7: full test-and-benchmark run in a VM

A safe run of the whole app, in a real VM (Bazzite first, then Fedora Atomic, Fedora, Ubuntu and
Debian), that:

- tests and benchmarks every operation **in the order it needs** (read-only first, then maintenance,
  then Advanced Mode; destructive safeguards only against loop devices; never a real user disk);
- checks the things only a real system can show: the Polkit prompts (KDE desktop and Gaming Mode),
  rpm-ostree vs bootc on Bazzite, the Phase 5 fresh-password check against a real Polkit (with the
  policy file installed in the VM only), real `flatpak` and tool output against the parsers, systemd's
  answers, whether `auth_admin_keep` is reused, and that the protected-unit list is complete;
- on the Phase 6 systems: that each is classified right, that rpm-ostree operations refuse where
  they should, and the real `pkcon --plain get-updates` output and exit codes (to replace the
  hand-written fixture);
- produces a **report of what works, what does not, and why**, with timings.

Rules for it: run only inside a disposable VM with a snapshot to roll back to; report only what
actually ran; anything that could not be tested is listed as unverified, with the reason.
