# Accessibility checklist (Phase 2)

What has been checked, how, and what still needs a person. "Automated" means a test in
`tests/ui/` runs it off-screen on every test run; it does not replace trying the app.

## Keyboard

| Check | Status |
|---|---|
| Ctrl+K (or the usual Find shortcut) jumps to search | Automated (`test_keyboard_only_walkthrough`) |
| Tab reaches each card's choice lists, favourite star and Run button | Automated |
| Space or Enter on a focused Run button runs the operation | Automated |
| Choice lists open and change with the keyboard (Up/Down, Alt+Down) | Qt default behaviour; not separately tested |
| Results tables can be focused and read row by row | Qt default behaviour; not separately tested |
| Removed cards never steal focus as stray windows while searching | Automated (`test_search_never_leaves_stray_card_windows`); this was a real bug found during the walkthrough and fixed |

## Gamepad

| Check | Status |
|---|---|
| Switch category, reach a choice list, change it, run, favourite: gamepad only | Automated with a simulated pad (`test_gamepad_only_walkthrough`) |
| Input pauses while a dialog or another window is in front | Automated (Phase 1b) |
| Confirmation dialog: move between Cancel and Confirm, confirm, cancel with B (Phase 3) | Automated with a simulated pad (`test_gamepad_in_dialog`); Cancel has the focus when it opens |
| High-risk confirmation: reach and tick “I understand”, then Confirm (Phase 4) | Automated with a simulated pad (`test_gamepad_must_tick_before_confirming`) |
| Saving an export | **Not possible by gamepad:** the file dialog takes no gamepad input. Copy works from the keyboard or mouse. |
| A real controller on Bazzite, in Desktop and Gaming Mode | **Not checked** (no device here) |

## Screen readers and visual

| Check | Status |
|---|---|
| Every visible button, list, field and table has an accessible name or text | Automated (`test_every_interactive_widget_has_an_accessible_name_or_text`) |
| Result status is given in words (OK, Warning, Failed…), not by colour alone | Automated, and status symbols (● ▲ ✖ ○ ?) differ in shape |
| Favourite state is announced ("In favourites" / "Not in favourites") | Set as the star's accessible description; not heard through a reader |
| Orca (or KDE's screen reader setup) reads the window sensibly | **Not checked** |
| Readable in KDE's dark and light themes; the focused control is easy to see from a couch | Follows Plasma's colour scheme and fonts (`test_desktop_look`); **not checked** on a real display |
| Larger system font sizes do not clip cards or results | **Not checked** |
| Confirmation dialog and the "maintenance is off" note read sensibly with a screen reader (Phase 3) | **Not checked** |
| The system's own permission prompt appears above the app, also in Gaming Mode (Phase 3) | **Not checked** |
| The Advanced Mode banner is announced by a screen reader and readable in both themes (Phase 4) | **Not checked** |

The unchecked rows need the owner's machine. They are the Phase 2 exit criteria still open.
