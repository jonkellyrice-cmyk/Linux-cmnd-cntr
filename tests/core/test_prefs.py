import os
import stat
import tempfile
import unittest
from pathlib import Path

from lcc.core.prefs import MAX_RECENTS, Prefs, PrefsStore, parse_prefs

KNOWN = {"a.one", "a.two", "a.three"}


class PrefsLogic(unittest.TestCase):
    def test_toggle_favourite(self):
        p = Prefs().toggle_favourite("a.one").toggle_favourite("a.two")
        self.assertEqual(p.favourites, ("a.one", "a.two"))
        self.assertEqual(p.toggle_favourite("a.one").favourites, ("a.two",))

    def test_recents_newest_first_without_duplicates_and_capped(self):
        p = Prefs()
        for op in ("a.one", "a.two", "a.one"):
            p = p.add_recent(op)
        self.assertEqual(p.recents, ("a.one", "a.two"))
        for i in range(MAX_RECENTS + 5):
            p = p.add_recent(f"x.op{i}")
        self.assertEqual(len(p.recents), MAX_RECENTS)
        self.assertEqual(p.recents[0], f"x.op{MAX_RECENTS + 4}")


class PrefsParsing(unittest.TestCase):
    def test_unknown_ids_wrong_types_and_duplicates_dropped(self):
        p = parse_prefs('{"favourites": ["a.one", "evil.op", 3, "a.one", null], "recents": "a.two"}', KNOWN)
        self.assertEqual(p.favourites, ("a.one",))
        self.assertEqual(p.recents, ())

    def test_corrupt_or_missing_file_gives_empty_prefs(self):
        for text in (None, "", "{not json", "[1, 2]", '"text"', "null"):
            with self.subTest(text=text):
                self.assertEqual(parse_prefs(text, KNOWN), Prefs())

    def test_deeply_nested_or_huge_file_gives_empty_prefs(self):  # audit 2026-12-27
        for text in ("[" * 200000, '{"favourites": [' + '"x",' * 100000 + '"x"]}'):
            self.assertEqual(parse_prefs(text, {"x"}), Prefs((), ()))

    def test_file_cannot_add_fields_or_operations(self):
        p = parse_prefs('{"favourites": ["a.two"], "risk": {"a.two": 4}, "operations": [{"id": "x"}]}', KNOWN)
        self.assertEqual(p, Prefs(favourites=("a.two",)))


class PrefsFile(unittest.TestCase):
    def test_round_trip_private_and_atomic(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sub" / "prefs.json"
            store = PrefsStore(path)
            self.assertEqual(store.load(KNOWN), Prefs())
            self.assertTrue(store.save(Prefs(("a.one",), ("a.two", "a.three"))))
            self.assertEqual(store.load(KNOWN), Prefs(("a.one",), ("a.two", "a.three")))
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual([p.name for p in path.parent.iterdir()], ["prefs.json"])  # no temp file left

    def test_unwritable_location_is_reported_not_raised(self):
        with tempfile.TemporaryDirectory() as d:
            blocker = Path(d) / "file"
            blocker.write_text("x")
            self.assertFalse(PrefsStore(blocker / "prefs.json").save(Prefs()))


if __name__ == "__main__":
    unittest.main()
