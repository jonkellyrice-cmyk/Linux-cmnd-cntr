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
| **5** Destructive framework (Destructive) | Approval list (empty), typed confirmation, 2-minute preview, target recheck, fresh Polkit password. **No destructive operation.** | Built (this phase) | Policy file not installed (R1); each future destructive operation approved one by one after loop-device tests in a VM |
| **6** Portability | `platform/` adapters for Fedora Atomic, Fedora, Ubuntu, Debian | Not started | Bazzite stays the reference platform |
| **7** Full VM test and benchmark run | See below | Not started | — |

## Phase 7: full test-and-benchmark run in a VM

A safe run of the whole app, in a real VM (Bazzite first, then the Phase 6 platforms), that:

- tests and benchmarks every operation **in the order it needs** (read-only first, then maintenance,
  then Advanced Mode; destructive safeguards only against loop devices; never a real user disk);
- checks the things only a real system can show: the Polkit prompts (KDE desktop and Gaming Mode),
  rpm-ostree vs bootc on Bazzite, the Phase 5 fresh-password check against a real Polkit (with the
  policy file installed in the VM only), real `flatpak` and tool output against the parsers, systemd's
  answers, whether `auth_admin_keep` is reused, and that the protected-unit list is complete;
- produces a **report of what works, what does not, and why**, with timings.

Rules for it: run only inside a disposable VM with a snapshot to roll back to; report only what
actually ran; anything that could not be tested is listed as unverified, with the reason.
