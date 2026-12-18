"""Edge detection, dead zone and auto-repeat (ported from yafti-gtk's InputTests)."""
import unittest

from lcc.input.controls import ControllerInput, button_glyph, legend_text


class InputTests(unittest.TestCase):
    def setUp(self):
        self.input = ControllerInput()
        self.input.update(set(), 0, 0, 0)

    def test_button_edges(self):
        for button in ("confirm", "back", "focus_search", "previous_tab", "next_tab", "left", "right",
                       "toggle_favourite"):
            self.assertEqual(self.input.update({button}, 0, 0, 0), [button])
            self.assertEqual(self.input.update({button}, 0, 0, 1), [])
            self.input.update(set(), 0, 0, 2)
            self.assertEqual(self.input.update({button}, 0, 0, 3), [button])
            self.input.update(set(), 0, 0, 4)

    def test_dead_zone_and_dominant_axis(self):
        self.assertEqual(self.input.update(set(), .34, -.34, 0), [])
        self.assertEqual(self.input.update(set(), .35, 0, 0), [])
        self.assertEqual(self.input.update(set(), .6, -.8, .1), ["up"])
        self.assertEqual(self.input.update({"down"}, 1, 0, .2), ["down"])

    def test_horizontal_stick_does_not_navigate(self):
        # Changed in Phase 2: D-pad left/right now report edges (to change a choice); the stick still does not.
        for x, y in [(-1, 0), (1, .5)]:
            self.assertEqual(self.input.update(set(), x, y, 0), [])

    def test_dpad_left_right_are_edges_without_repeat(self):
        self.assertEqual(self.input.update({"left"}, 0, 0, 0), ["left"])
        self.assertEqual(self.input.update({"left"}, 0, 0, 1), [])
        self.assertEqual(self.input.update({"right"}, 0, 0, 2), ["right"])

    def test_repeat_and_direction_change(self):
        self.assertEqual(self.input.update({"down"}, 0, 0, 0), ["down"])
        self.assertEqual(self.input.update({"down"}, 0, 0, .349), [])
        self.assertEqual(self.input.update({"down"}, 0, 0, .350), ["down"])
        self.assertEqual(self.input.update({"down"}, 0, 0, .449), [])
        self.assertEqual(self.input.update({"down"}, 0, 0, .451), ["down"])
        self.assertEqual(self.input.update({"up"}, 0, 0, .46), ["up"])

    def test_reset_requires_neutral(self):
        self.input.reset()
        self.assertEqual(self.input.update({"confirm"}, 0, 0, 0), [])
        self.assertEqual(self.input.update(set(), .8, 0, 1), [])
        self.assertEqual(self.input.update(set(), 0, 0, 2), [])
        self.assertEqual(self.input.update({"confirm"}, 0, 0, 3), ["confirm"])

    def test_unknown_buttons_produce_nothing(self):
        self.assertEqual(self.input.update({"toggle_startup"}, 0, 0, 0), [])


class LegendTests(unittest.TestCase):
    def test_default_xbox_glyphs(self):
        text = legend_text()
        self.assertIn("Ⓐ Run", text)
        self.assertIn("Ⓑ Back", text)
        self.assertIn("Ⓧ Search", text)
        self.assertIn("Ⓨ Favourite", text)
        self.assertEqual(button_glyph("focus_search"), "Ⓧ")

    def test_sony_labels(self):
        sony = legend_text({"confirm": 5, "back": 6, "focus_search": 7, "toggle_favourite": 8})
        self.assertIn("△ Favourite", sony)
        self.assertIn("✕ Run", sony)
        self.assertIn("○ Back", sony)
        self.assertEqual(button_glyph("focus_search", {"focus_search": 7}), "▢")

    def test_unknown_label_falls_back(self):
        self.assertEqual(button_glyph("confirm", {"confirm": 0}), "Ⓐ")


if __name__ == "__main__":
    unittest.main()
