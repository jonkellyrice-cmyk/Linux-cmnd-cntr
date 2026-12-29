"""Following the Plasma look when Qt cannot load it itself (lcc/ui/desktop_look.py)."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtGui import QColor, QIcon, QPalette
    from PySide6.QtWidgets import QApplication
    HAVE_QT, QT_ERROR = True, ""
except ImportError as exc:  # pragma: no cover
    HAVE_QT, QT_ERROR = False, str(exc)

# A Breeze Dark-like scheme, as Plasma writes it (values are illustrative).
SCHEME = """[General]
ColorScheme=TestDark
Name=Test Dark

[Colors:Window]
BackgroundNormal=32,35,38
ForegroundNormal=252,252,252
ForegroundInactive=161,169,177
ForegroundPositive=39,174,96
ForegroundNeutral=246,116,0
ForegroundNegative=218,68,83

[Colors:View]
BackgroundNormal=20,22,24
BackgroundAlternate=29,31,34
ForegroundNormal=252,252,252
ForegroundInactive=161,169,177
ForegroundActive=61,174,233
ForegroundLink=29,153,243

[Colors:Button]
BackgroundNormal=41,44,48
ForegroundNormal=252,252,252
ForegroundInactive=161,169,177

[Colors:Selection]
BackgroundNormal=61,174,233
ForegroundNormal=252,252,252

[Colors:Tooltip]
BackgroundNormal=41,44,48
ForegroundNormal=252,252,252
"""


@unittest.skipUnless(HAVE_QT, f"Qt unavailable: {QT_ERROR}")
class DesktopLook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from lcc.ui import desktop_look, theme
        self.look, self.theme = desktop_look, theme
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / ".config").mkdir()
        (self.home / ".local/share/color-schemes").mkdir(parents=True)
        self.env = {"XDG_CURRENT_DESKTOP": "KDE", "XDG_CONFIG_DIRS": str(self.home / "etc"),
                    "XDG_DATA_DIRS": str(self.home / "usr")}
        # Undo everything apply_desktop_look changes, whatever a test does.
        saved = (self.app.style().name(), QPalette(self.app.palette()), self.app.font(),
                 dict(theme.STATUS_COLOURS), dict(theme.RISK_COLOURS), theme.FIXED_FONT, QIcon.themeName())

        def restore():
            self.app.setStyle(saved[0])
            self.app.setPalette(saved[1])
            self.app.setFont(saved[2])
            theme.STATUS_COLOURS.update(saved[3])
            theme.RISK_COLOURS.update(saved[4])
            theme.FIXED_FONT = saved[5]
            QIcon.setThemeName(saved[6])
            self.tmp.cleanup()
        self.addCleanup(restore)

    def write(self, rel, text):
        p = self.home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def test_reads_kde_files_leniently(self):
        p = self.write("a.conf", "# comment\n[General]\nfont[$e]=Noto Sans,10\nnoequals\n[X]\nk = v \n")
        self.assertEqual(self.look.read_kconfig(p), {"General": {"font": "Noto Sans,10"}, "X": {"k": "v"}})
        self.assertEqual(self.look.read_kconfig(self.home / "missing"), {})
        big = self.write("big.conf", "[A]\n" + "k=v\n" * 70000)
        self.assertEqual(self.look.read_kconfig(big), {})

    def test_scheme_named_in_kdeglobals_is_the_base_and_kdeglobals_wins(self):
        self.write(".local/share/color-schemes/TestDark.colors", SCHEME)
        self.write(".config/kdeglobals", "[General]\nColorScheme=TestDark\n[Colors:Selection]\nBackgroundNormal=200,0,200\n")
        s = self.look.plasma_settings(self.env, self.home)
        self.assertEqual(self.look.colour(s, "Window", "BackgroundNormal"), QColor(32, 35, 38))
        self.assertEqual(self.look.colour(s, "Selection", "BackgroundNormal"), QColor(200, 0, 200))  # the accent

    def test_system_files_are_found_and_user_settings_win_over_them(self):
        self.write("usr/color-schemes/TestDark.colors", SCHEME)
        self.write("etc/kdeglobals", "[General]\nColorScheme=TestDark\n[Icons]\nTheme=breeze-dark\n")
        self.write(".config/kdeglobals", "[Icons]\nTheme=papirus\n")
        s = self.look.plasma_settings(self.env, self.home)
        self.assertTrue(self.look.has_colours(s))
        self.assertEqual(s["Icons"]["Theme"], "papirus")

    def test_a_scheme_name_cannot_point_outside_the_scheme_folders(self):
        self.write("evil.colors", SCHEME)
        self.write(".config/kdeglobals", "[General]\nColorScheme=../../evil\n")
        self.assertFalse(self.look.has_colours(self.look.plasma_settings(self.env, self.home)))

    def test_broken_colours_are_ignored(self):
        s = {"Colors:Window": {"A": "1,2", "B": "a,b,c", "C": "300,0,0", "D": "1,2,3,4"}}
        self.assertIsNone(self.look.colour(s, "Window", "A"))
        self.assertIsNone(self.look.colour(s, "Window", "B"))
        self.assertIsNone(self.look.colour(s, "Window", "C"))
        self.assertEqual(self.look.colour(s, "Window", "D"), QColor(1, 2, 3, 4))

    def test_palette_follows_the_scheme(self):
        s = self.look.read_kconfig(self.write("s.colors", SCHEME))
        pal = self.look.build_palette(s, QPalette())
        self.assertEqual(pal.color(QPalette.Active, QPalette.Window), QColor(32, 35, 38))
        self.assertEqual(pal.color(QPalette.Active, QPalette.Base), QColor(20, 22, 24))
        self.assertEqual(pal.color(QPalette.Active, QPalette.Highlight), QColor(61, 174, 233))
        self.assertEqual(pal.color(QPalette.Disabled, QPalette.Text), QColor(161, 169, 177))
        self.assertEqual(pal.color(QPalette.Active, QPalette.PlaceholderText), QColor(161, 169, 177))

    def test_markers_take_plasma_green_orange_red_and_blue(self):
        from lcc.core.model import RiskLevel, Status
        s = self.look.read_kconfig(self.write("s.colors", SCHEME))
        status, risk = self.look.marker_colours(s)
        self.assertEqual(status[Status.OK], QColor(39, 174, 96))
        self.assertEqual(status[Status.WARNING], QColor(246, 116, 0))
        self.assertEqual(status[Status.FAILED], QColor(218, 68, 83))
        self.assertEqual(risk[RiskLevel.LOW], QColor(61, 174, 233))
        self.assertEqual(risk[RiskLevel.HIGH], QColor(218, 68, 83))
        self.assertEqual(self.look.marker_colours({}), ({}, {}))

    def test_only_when_qt_did_not_load_kde_itself_and_only_in_kde_or_gaming_mode(self):
        f = self.look.should_follow
        self.assertFalse(f("Breeze", {"XDG_CURRENT_DESKTOP": "KDE"}, self.home))
        self.assertTrue(f("fusion", {"XDG_CURRENT_DESKTOP": "KDE"}, self.home))
        self.assertFalse(f("fusion", {"XDG_CURRENT_DESKTOP": "GNOME"}, self.home))
        self.assertFalse(f("fusion", {}, self.home))
        self.assertFalse(f("fusion", {"XDG_CURRENT_DESKTOP": "gamescope"}, self.home))
        self.write(".config/kdeglobals", "[General]\n")
        self.assertTrue(f("fusion", {"XDG_CURRENT_DESKTOP": "gamescope"}, self.home))

    def test_applies_the_whole_look(self):
        from lcc.core.model import RiskLevel, Status
        self.write(".local/share/color-schemes/TestDark.colors", SCHEME)
        self.write(".config/kdeglobals", "[General]\nColorScheme=TestDark\nfont=Noto Sans,11,-1,5,400,0,0,0,0,0\n"
                                         "fixed=Hack,9,-1,5,400,0,0,0,0,0\n[Icons]\nTheme=breeze-dark\n")
        said = self.look.apply_desktop_look(self.app, self.env, self.home)
        self.assertIn("TestDark", said)
        self.assertEqual(self.app.style().name().lower(), "fusion")
        self.assertEqual(self.app.palette().color(QPalette.Window), QColor(32, 35, 38))
        self.assertEqual(self.app.font().family(), "Noto Sans")
        self.assertEqual(self.theme.fixed_font().family(), "Hack")
        self.assertEqual(QIcon.themeName(), "breeze-dark")
        self.assertEqual(self.theme.STATUS_COLOURS[Status.OK], QColor(39, 174, 96))
        self.assertEqual(self.theme.RISK_COLOURS[RiskLevel.HIGH], QColor(218, 68, 83))

    def test_nothing_changes_without_plasma_colours_or_outside_kde(self):
        before = self.app.palette().color(QPalette.Window)
        self.assertIn("no Plasma colour", self.look.apply_desktop_look(self.app, self.env, self.home))
        self.assertIn("left to Qt", self.look.apply_desktop_look(self.app, {"XDG_CURRENT_DESKTOP": "GNOME"},
                                                                 self.home))
        self.assertEqual(self.app.palette().color(QPalette.Window), before)


if __name__ == "__main__":
    unittest.main()
