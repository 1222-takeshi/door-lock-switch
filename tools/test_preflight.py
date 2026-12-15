"""Synthetic tests for tools/preflight.py: logging git shim, temporary repos."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parent / "preflight.py"
REAL_GIT = shutil.which("git")
FILES = ("firmware/door_lock.ino", "firmware/battery_estimator.h", "tools/bench.sh",
         "tools/light_servo_bench/light_servo_bench.ino")


def snapshot(top, skip):
    out = {}
    for d, _, names in os.walk(top):
        for n in names:
            p = os.path.join(d, n)
            if p == str(skip):
                continue
            st = os.lstat(p)
            data = Path(p).read_bytes() if os.path.isfile(p) and not os.path.islink(p) else b""
            out[p] = (st.st_mtime_ns, st.st_size, hashlib.sha256(data).hexdigest())
    return out


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo, self.home = self.tmp / "repo", self.tmp / "home"
        self.bin, self.log = self.tmp / "bin", self.tmp / "calls.log"
        for d in (self.repo, self.home, self.bin):
            d.mkdir()
        (self.bin / "git").write_text(f'#!/bin/sh\nprintf "git %s\\n" "$*" >>"$MOCK_LOG"\nexec "{REAL_GIT}" "$@"\n')
        (self.bin / "git").chmod(0o755)
        for f in FILES:
            (self.repo / f).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / f).write_text("x\n")
        env = dict(self.env(), GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "init"]):
            subprocess.run([REAL_GIT, "-C", str(self.repo)] + args, env=env, check=True)
        self.head = subprocess.run([REAL_GIT, "-C", str(self.repo), "rev-parse", "HEAD"], env=env,
                                   capture_output=True, text=True, check=True).stdout.strip()

    def env(self, **extra):
        env = dict(PATH=str(self.bin), HOME=str(self.home), MOCK_LOG=str(self.log), GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull)
        env.update(extra)
        return env

    def run_tool(self, os_name="linux", **extra):
        self.log.write_text("")
        before = snapshot(self.tmp, self.log)
        r = subprocess.run([sys.executable, "-I", str(TOOL), "--root", str(self.repo), "--os", os_name],
                           env=self.env(**extra), capture_output=True, text=True, timeout=30)
        self.assertEqual(before, snapshot(self.tmp, self.log), "files changed under the test tree")
        allowed = {f"git -C {self.repo} --no-optional-locks -c core.fsmonitor=false {c}"
                   for c in ("rev-parse HEAD", "status --porcelain")}
        for call in self.log.read_text().splitlines():
            self.assertIn(call, allowed)
        return r.returncode, r.stdout + r.stderr

    def test_complete_clean(self):
        rc, out = self.run_tool()
        self.assertEqual(rc, 0, out)
        for s in (self.head, "worktree   : clean", "present    : tools/bench.sh",
                  "FINDINGS: none", "STILL TO CONFIRM", "board identity", "never selects one", "not an acceptance"):
            self.assertIn(s, out)

    def test_dirty_missing_files_and_no_repo(self):
        (self.repo / "firmware/door_lock.ino").write_text("changed\n")
        (self.repo / "notes.txt").write_text("new\n")
        rc, out = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn("worktree   : dirty (2 paths)", out)
        (self.repo / "tools/bench.sh").unlink()
        rc, out = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn("missing    : tools/bench.sh", out)
        shutil.rmtree(self.repo / ".git")
        rc, out = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn("commit     : unknown", out)

    def test_unsupported_os_and_no_port_code(self):
        rc, out = self.run_tool("windows")
        self.assertEqual(rc, 2, out)
        src = TOOL.read_text()
        for word in ("termios", "fcntl", "serial.", "os.open", "socket"):
            self.assertNotIn(word, src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
