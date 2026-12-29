"""Update Linux Command Center: preview, fingerprint and run, with a fake GitHub and a fake pkexec."""
import unittest
from dataclasses import dataclass, field

from lcc.backends import app_update as au
from lcc.backends.exec import ExecResult
from lcc.core.model import KeyValue, Status, Table
from lcc.operations import app_update as op

OLD = "1" * 40
NEW = "2" * 40


def commit(sha, title, date="2026-12-29T10:00:00Z"):
    return {"sha": sha, "commit": {"message": f"{title}\n\nmore", "committer": {"date": date}}}


@dataclass
class FakeExec:
    code: int = 0
    timed_out: bool = False
    calls: list = field(default_factory=list)

    def run(self, name, args, timeout=15):
        self.calls.append((name, tuple(args), timeout))
        return ExecResult((name, *args), self.code, "", "boom" if self.code else "", timed_out=self.timed_out)


class Ctx:
    def __init__(self, updater):
        self.app_update = updater


def updater(installed=OLD, latest=NEW, here=True, fails=False, executor=None, relation="ahead"):
    def fetch(url):
        if fails:
            raise au.UpdateUnavailable("GitHub could not be reached (offline)")
        if url == f"{au.API}/commits/main":
            return commit(latest, "Add the update button")
        if url == f"{au.API}/compare/{installed}...{latest}":
            if relation is None:
                raise au.UpdateUnavailable("not found")
            return {"status": relation,
                    "commits": [commit("3" * 40, "Compact list"), commit(latest, "Add the update button")]}
        raise AssertionError(url)

    class Up(au.AppUpdater):
        def installed_commit(self):
            return installed
    return Up(executor=executor or FakeExec(), fetch=fetch, trusted=lambda p: here)


class Parsing(unittest.TestCase):
    def test_version(self):
        v = au.parse_version(commit(NEW, "Title line"))
        self.assertEqual((v.commit, v.short, v.date, v.title), (NEW, NEW[:7], "2026-12-29", "Title line"))

    def test_bad_answers_are_refused(self):
        for data in (None, [], {}, {"sha": "main"}, {"sha": ("ab" * 20).upper()}):
            with self.subTest(data=data), self.assertRaises(au.UpdateUnavailable):
                au.parse_version(data)
        for data in ({"commits": "x", "status": "ahead"}, {"commits": [], "status": "sideways"}, {"commits": []}):
            with self.subTest(data=data), self.assertRaises(au.UpdateUnavailable):
                au.parse_changes(data)

    def test_only_the_fixed_addresses_are_fetched(self):
        for url in ("https://example.com/x", "http://api.github.com/repos/jonkellyrice-cmyk/Linux-cmnd-cntr/x",
                    "https://api.github.com/repos/someone/else/commits/main"):
            with self.subTest(url=url), self.assertRaises(au.UpdateUnavailable):
                au.fetch_json(url)

    def test_installed_commit_reads_only_a_full_id(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = f"{d}/source-commit"
            for text, want in ((NEW + "\n", NEW), ("main\n", None), (NEW[:7], None), ("", None)):
                with open(path, "w") as f:
                    f.write(text)
                self.assertEqual(au.AppUpdater(source_file=path).installed_commit(), want)
            self.assertIsNone(au.AppUpdater(source_file=f"{d}/missing").installed_commit())


class Preview(unittest.TestCase):
    def test_not_installed_with_the_installer(self):
        r = op.preview_update_self({}, Ctx(updater(here=False)))
        self.assertIs(r.status, Status.UNSUPPORTED)
        with self.assertRaises(RuntimeError):
            op.fingerprint_update_self({}, Ctx(updater(here=False)))

    def test_offline(self):
        r = op.preview_update_self({}, Ctx(updater(fails=True)))
        self.assertIs(r.status, Status.FAILED)
        self.assertIn("offline", r.summary)
        with self.assertRaises(RuntimeError):
            op.fingerprint_update_self({}, Ctx(updater(fails=True)))

    def test_newer_version_lists_what_is_new(self):
        r = op.preview_update_self({}, Ctx(updater()))
        self.assertIs(r.status, Status.WARNING)
        self.assertIn(NEW[:7], r.summary)
        kv = next(s for s in r.sections if isinstance(s, KeyValue))
        self.assertIn(("Installed now", OLD[:7]), kv.pairs)
        table = next(s for s in r.sections if isinstance(s, Table))
        self.assertEqual([row[1] for row in table.rows], ["Compact list", "Add the update button"])

    def test_installed_is_newer_or_unknown_to_github(self):
        r = op.preview_update_self({}, Ctx(updater(relation="behind")))
        self.assertIn("go back", r.summary)
        self.assertFalse(any(isinstance(s, Table) for s in r.sections))
        for relation in ("diverged", None):
            with self.subTest(relation=relation):
                r = op.preview_update_self({}, Ctx(updater(relation=relation)))
                self.assertIn("not on the main branch", r.summary)
                self.assertIs(r.status, Status.WARNING)

    def test_up_to_date(self):
        r = op.preview_update_self({}, Ctx(updater(installed=NEW)))
        self.assertIs(r.status, Status.OK)
        self.assertIn("already the newest", r.summary)

    def test_installed_before_updates_were_offered(self):
        r = op.preview_update_self({}, Ctx(updater(installed=None)))
        self.assertIs(r.status, Status.WARNING)

    def test_fingerprint_is_the_newest_commit(self):
        self.assertEqual(op.fingerprint_update_self({}, Ctx(updater())), NEW)


class Run(unittest.TestCase):
    def run_op(self, executor, confirmed=NEW):
        return op.run_update_confirmed({}, Ctx(updater(executor=executor)), confirmed)

    def test_installs_exactly_the_confirmed_commit(self):
        ex = FakeExec()
        r = self.run_op(ex, confirmed=OLD)  # whatever the person confirmed, not whatever is newest now
        self.assertIs(r.status, Status.OK)
        self.assertEqual(ex.calls, [("pkexec", (au.HELPER, OLD), au.INSTALL_TIMEOUT_S)])
        self.assertIn("Restart", r.summary)

    def test_the_plain_run_refuses(self):
        ex = FakeExec()
        r = op.run_update_self({}, Ctx(updater(executor=ex)))
        self.assertIs(r.status, Status.FAILED)
        self.assertEqual(ex.calls, [])

    def test_no_or_bad_confirmed_commit_runs_nothing(self):
        for confirmed in (None, "", "main", NEW[:7], NEW.upper()):
            with self.subTest(confirmed=confirmed):
                ex = FakeExec()
                self.assertIs(self.run_op(ex, confirmed).status, Status.FAILED)
                self.assertEqual(ex.calls, [])

    def test_password_prompt_closed(self):
        for code in (126, 127):
            with self.subTest(code=code):
                r = self.run_op(FakeExec(code=code))
                self.assertIs(r.status, Status.FAILED)
                self.assertIn("permission", r.summary)

    def test_each_helper_exit_says_what_happened(self):
        for code, status, words in ((3, Status.FAILED, "Nothing was changed"), (4, Status.FAILED, "still in place"),
                                    (5, Status.WARNING, "new version is installed"),
                                    (2, Status.FAILED, "Nothing was changed"), (1, Status.FAILED, "Nothing was changed")):
            with self.subTest(code=code):
                r = self.run_op(FakeExec(code=code))
                self.assertIs(r.status, status)
                self.assertIn(words, r.summary)

    def test_timeout_is_unknown(self):
        r = self.run_op(FakeExec(code=-9, timed_out=True))
        self.assertIs(r.status, Status.UNKNOWN)

    def test_not_installed_with_the_installer(self):
        ex = FakeExec()
        r = op.run_update_confirmed({}, Ctx(updater(here=False, executor=ex)), NEW)
        self.assertIs(r.status, Status.UNSUPPORTED)
        self.assertEqual(ex.calls, [])


class OneAnswer(unittest.TestCase):
    def test_preview_and_fingerprint_share_one_answer(self):
        answers = iter([commit(OLD, "a"), commit(NEW, "b")])
        now = [100.0]
        up = au.AppUpdater(fetch=lambda url: next(answers), trusted=lambda p: True, clock=lambda: now[0])
        self.assertEqual(up.latest().commit, OLD)
        now[0] += au.SAME_ANSWER_S - 1
        self.assertEqual(up.latest().commit, OLD)  # moments later: the same answer
        now[0] += 2
        self.assertEqual(up.latest().commit, NEW)  # later: asked again


class ThroughTheService(unittest.TestCase):
    """The service hands the run the fingerprint that was confirmed, never a newer one."""

    def test_run_gets_the_confirmed_fingerprint(self):
        from lcc.core.audit import NullAuditLog
        from lcc.core.model import RiskLevel
        from lcc.core.registry import Registry
        from lcc.core.service import OperationRefused, OperationService
        from lcc.operations import app_update as mod
        ex = FakeExec()
        newest = [NEW]

        def fetch(url):
            return commit(newest[0], "x")
        up = au.AppUpdater(executor=ex, fetch=fetch, trusted=lambda p: True, clock=lambda: 0.0)
        up.installed_commit = lambda: OLD
        reg = Registry()
        mod.register(reg)
        svc = OperationService(reg, Ctx(up), NullAuditLog(), max_risk=RiskLevel.MODERATE)
        _preview, token = svc.preview("maintenance.update_self")
        svc.run("maintenance.update_self", confirmation=token)
        self.assertEqual(ex.calls[-1][1], (au.HELPER, NEW))
        # main moves on after the preview: refused, nothing more runs
        _preview, token = svc.preview("maintenance.update_self")
        up._cached = None
        newest[0] = "3" * 40
        with self.assertRaises(OperationRefused):
            svc.run("maintenance.update_self", confirmation=token)
        self.assertEqual(len(ex.calls), 1)
