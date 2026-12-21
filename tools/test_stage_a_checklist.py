"""Synthetic tests for tools/stage_a_checklist.py (temp repo, fake HOME and /dev)."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parent / "stage_a_checklist.py"
FILES = ("firmware/door_lock.ino", "firmware/battery_estimator.h", "firmware/light_press.h", "tools/bench.sh",
         "tools/light_servo_bench/light_servo_bench.ino")
ALL = ["--confirm", "photo", "--confirm", "board", "--confirm", "gpio35-gnd", "--confirm", "no-servo",
       "--port", "/dev/ttyUSB0"]


class ChecklistTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo, self.home, self.bin, self.dev = (self.tmp / n for n in ("repo", "home", "bin", "dev"))
        for d in (self.repo, self.home, self.bin, self.dev):
            d.mkdir()
        # Include the scripts in the snapshot so normal import cache writes count.
        shutil.copy(TOOL, self.tmp)
        shutil.copy(TOOL.with_name("preflight.py"), self.tmp)
        for f in FILES:
            (self.repo / f).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / f).write_text("x\n")
        self.env = dict(os.environ, HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
                        PATH=str(self.bin) + os.pathsep + os.environ["PATH"])
        for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "i"]):
            subprocess.run(["git", "-C", str(self.repo)] + args, env=self.env, check=True)

    def toolchain(self):
        cli = self.bin / "arduino-cli"
        cli.write_text("#!/bin/sh\ntouch \"$HOME/ran\"\n")
        cli.chmod(0o755)
        p = self.home / ".arduino15/packages/esp32/hardware/esp32/4.0.0/platform.txt"
        p.parent.mkdir(parents=True)
        p.write_text("n=1\n")
        lib = self.home / "Arduino/libraries/ESP32Servo/library.properties"
        lib.parent.mkdir(parents=True)
        lib.write_text("name=ESP32Servo\nversion=3.2.1\n")

    def run_tool(self, *extra):
        before = sorted(str(p) for p in self.tmp.rglob("*"))
        r = subprocess.run([sys.executable, "-I", str(self.tmp / TOOL.name), "--root", str(self.repo), "--os", "linux",
                            "--dev", str(self.dev), *extra], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(before, sorted(str(p) for p in self.tmp.rglob("*")), "tool changed files")
        self.assertFalse((self.home / "ran").exists(), "arduino-cli was run")
        return r.returncode, r.stdout + r.stderr

    def test_ready_only_with_everything(self):
        self.toolchain()
        rc, out = self.run_tool(*ALL)
        self.assertEqual(rc, 0, out)
        self.assertIn("RESULT: READY", out)

    def test_resume_note_printed_even_when_ready(self):
        self.toolchain()
        for extra in (ALL, ()):
            _, out = self.run_tool(*extra)
            self.assertIn("Resumed after an interruption", out)
            self.assertIn("earlier runs do not carry over", out)

    def test_each_missing_confirmation_blocks(self):
        self.toolchain()
        for k in ("photo", "board", "gpio35-gnd", "no-servo"):
            args = list(ALL)
            i = args.index(k)
            del args[i - 1:i + 1]
            rc, out = self.run_tool(*args)
            self.assertEqual(rc, 1, k)
            self.assertIn("NOT READY", out)
            self.assertIn(f"[ ] {k}", out)
        rc, out = self.run_tool(*ALL[:-2])
        self.assertEqual(rc, 1)
        self.assertIn("[ ] port", out)

    def test_no_confirmations_not_ready(self):
        self.toolchain()
        rc, out = self.run_tool()
        self.assertEqual(rc, 1)
        self.assertNotIn("RESULT: READY", out)

    def test_preflight_findings_block_even_if_confirmed(self):
        rc, out = self.run_tool(*ALL)  # no toolchain installed
        self.assertEqual(rc, 1)
        self.assertIn("NOT READY: 3 preflight finding(s)", out)
        self.assertIn("arduino-cli: not found", out)

    def test_port_is_never_opened(self):
        self.toolchain()
        fifo = self.dev / "ttyUSB0"
        os.mkfifo(fifo)  # opening it for read would block
        rc, out = self.run_tool(*ALL[:-2], "--port", str(fifo))
        self.assertEqual(rc, 0, out)
        self.assertIn("not opened or verified", out)

    def test_placeholder_or_forged_port_is_not_named(self):
        self.toolchain()
        for bad in ("PORT", "port", "x\n[x] fake", "x\x1b[2Jy"):
            rc, out = self.run_tool(*ALL[:-2], "--port", bad)
            self.assertEqual(rc, 1, repr(bad))
            self.assertIn("[ ] port: not named (", out)
            self.assertNotIn("[x] fake", out)
            self.assertIn("NOT READY", out)

    def test_repeated_port_or_confirm_rejected(self):
        self.toolchain()
        for extra in (ALL + ["--port", "/dev/ttyUSB1"], ALL + ["--port=/dev/ttyUSB0"],
                      ALL + ["--confirm", "photo"]):
            with self.subTest(extra=extra[len(ALL):]):
                rc, out = self.run_tool(*extra)
                self.assertEqual(rc, 2, out)
                self.assertIn("give each once", out)
                self.assertNotIn("RESULT", out)

    def test_usage_error(self):
        r = subprocess.run([sys.executable, "-I", "-B", str(TOOL), "--os", "windows"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
