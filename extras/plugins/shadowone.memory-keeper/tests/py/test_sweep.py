import os
import socket
import time

from helpers import Case

from memkeeper import actions, sweep
from memkeeper import state as st

HOUR = 3600
DAY = 24 * HOUR
BIG = 256 * 1024


def make_file(path, size=16, mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(os.urandom(size))
    if mtime is not None:
        os.utime(path, (mtime, mtime))


class Sweep(Case):
    def setUp(self):
        super().setUp()
        self.assertTrue(self.env.tmp_dir.startswith(self.tmp + os.sep))
        self.assertTrue(self.env.runtime_dir.startswith(self.tmp + os.sep))
        self._min = sweep.SWEEP_MIN_BYTES
        sweep.SWEEP_MIN_BYTES = 64 * 1024
        # Files made now are three days old by this clock; a fresh one gets an mtime near it.
        self.env.now_wall = time.time() + 3 * DAY
        self.claude = os.path.join(self.env.tmp_dir, "claude-%d" % self.env.uid)

    def tearDown(self):
        sweep.SWEEP_MIN_BYTES = self._min
        super().tearDown()

    def fresh(self, path):
        t = self.env.now_wall - HOUR
        for root, _dirs, files in os.walk(path):
            for n in files:
                os.utime(os.path.join(root, n), (t, t))

    def removed(self, result):
        return sorted(os.path.relpath(r["path"], self.tmp) for r in result["removed"])

    def test_claude_folders_of_ended_sessions_go_running_and_recent_ones_stay(self):
        live = self.env.add_session(10, 1)
        make_file(os.path.join(self.claude, "s", "old", "scratchpad", "a.txt"))
        make_file(os.path.join(self.claude, "s", "new", "scratchpad", "a.txt"))
        self.fresh(os.path.join(self.claude, "s", "new"))
        make_file(os.path.join(self.claude, "-home-me", live, "tasks", "t.output"))
        make_file(os.path.join(self.claude, "-home-me", "dead-session", "tasks", "t.output"))
        make_file(os.path.join(self.claude, "notes.bak"))
        result = actions.sweep_now(self.env)
        top = "tmpfs/claude-%d" % self.env.uid
        self.assertEqual(self.removed(result), sorted([top + "/s/old", top + "/-home-me/dead-session", top + "/notes.bak"]))
        self.assertTrue(os.path.exists(os.path.join(self.claude, "s", "new")))
        self.assertTrue(os.path.exists(os.path.join(self.claude, "-home-me", live)))

    def test_tmp_only_big_idle_unused_plain_folders_go(self):
        t = self.env.tmp_dir
        make_file(os.path.join(t, "big-cache", "blob"), BIG)
        make_file(os.path.join(t, "small-cache", "blob"), 16)
        make_file(os.path.join(t, "big-fresh", "blob"), BIG)
        self.fresh(os.path.join(t, "big-fresh"))
        make_file(os.path.join(t, ".hidden-big", "blob"), BIG)
        make_file(os.path.join(t, "big-open", "blob"), BIG)
        make_file(os.path.join(t, "big-cwd", "blob"), BIG)
        make_file(os.path.join(t, "big-mapped", "lib.so"), BIG)
        make_file(os.path.join(t, "big-sock", "blob"), BIG)
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(os.path.join(t, "big-sock", "s"))
        self.addCleanup(sock.close)
        self.env.add_proc(20, comm="tool")
        base = os.path.join(self.env.proc, "20")
        os.makedirs(os.path.join(base, "fd"))
        os.symlink(os.path.join(t, "big-open", "blob"), os.path.join(base, "fd", "3"))
        os.symlink(os.path.join(t, "big-cwd"), os.path.join(base, "cwd"))
        with open(os.path.join(base, "maps"), "w") as fh:
            fh.write("7f00-7f01 r-xp 00000000 00:1f 42                         %s\n" % os.path.join(t, "big-mapped", "lib.so"))
        result = actions.sweep_now(self.env)
        self.assertEqual(self.removed(result), ["tmpfs/big-cache"])
        self.assertGreaterEqual(result["freedBytes"], BIG)
        for kept in ("small-cache", "big-fresh", ".hidden-big", "big-open", "big-cwd", "big-mapped", "big-sock"):
            self.assertTrue(os.path.exists(os.path.join(t, kept)), kept)

    def test_links_are_never_followed(self):
        outside = os.path.join(self.tmp, "precious")
        make_file(os.path.join(outside, "blob"), BIG)
        os.symlink(outside, os.path.join(self.env.tmp_dir, "link-to-precious"))
        os.makedirs(self.claude)
        os.symlink(outside, os.path.join(self.claude, "s"))
        result = actions.sweep_now(self.env)
        self.assertEqual(result["removed"], [])
        self.assertTrue(os.path.exists(os.path.join(outside, "blob")))

    def test_shell_logs_go_only_when_their_shell_is_gone(self):
        qs = os.path.join(self.env.runtime_dir, "quickshell")
        for name in ("live", "dead"):
            make_file(os.path.join(qs, "by-id", name, "log.qslog"), BIG)
        os.makedirs(os.path.join(qs, "by-pid"))
        self.env.add_proc(30, comm="quickshell")
        os.symlink(os.path.join(qs, "by-id", "live"), os.path.join(qs, "by-pid", "30"))
        os.symlink(os.path.join(qs, "by-id", "dead"), os.path.join(qs, "by-pid", "31"))
        result = actions.sweep_now(self.env)
        self.assertEqual(self.removed(result), ["run/quickshell/by-id/dead"])
        self.assertTrue(os.path.exists(os.path.join(qs, "by-id", "live", "log.qslog")))
        self.assertEqual(os.listdir(os.path.join(qs, "by-pid")), ["30"])

    def test_dry_run_removes_nothing_and_writes_no_history(self):
        make_file(os.path.join(self.env.tmp_dir, "big-cache", "blob"), BIG)
        result = actions.sweep_now(self.env, dry_run=True)
        self.assertEqual(self.removed(result), ["tmpfs/big-cache"])
        self.assertTrue(os.path.exists(os.path.join(self.env.tmp_dir, "big-cache")))
        self.assertEqual(st.read_history(), [])

    def test_a_real_sweep_is_recorded(self):
        make_file(os.path.join(self.env.tmp_dir, "big-cache", "blob"), BIG)
        actions.sweep_now(self.env)
        events = [e for e in st.read_history() if e["event"] == "sweep"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["count"], 1)

    def test_the_tick_sweeps_every_six_hours_and_not_with_auto_off(self):
        make_file(os.path.join(self.env.tmp_dir, "a", "blob"), BIG)
        first = actions.tick(self.env)
        self.assertEqual(len(first["sweep"]["removed"]), 1)
        make_file(os.path.join(self.env.tmp_dir, "b", "blob"), BIG)
        self.env.now_wall += HOUR
        self.assertIsNone(actions.tick(self.env)["sweep"])
        self.assertTrue(os.path.exists(os.path.join(self.env.tmp_dir, "b")))
        self.env.now_wall += 6 * HOUR
        self.assertEqual(len(actions.tick(self.env)["sweep"]["removed"]), 1)
        cfg = st.load_config()
        cfg["auto"] = False
        st.save_config(cfg)
        self.env.now_wall += 7 * HOUR
        self.assertIsNone(actions.tick(self.env)["sweep"])

    def test_a_clock_set_back_does_not_stop_sweeps(self):
        sweep.mark_run(self.env.now_wall + 30 * DAY)
        self.assertTrue(sweep.due(self.env.now_wall))
