"""Synthetic tests of the upload guard in tools/bench.sh (no hardware).

bench.sh runs against a stub arduino-cli that only records its arguments,
fakes 'compile' and refuses everything else (exit 97). Uploads are only
answered with UPLOAD under BENCH_DRY_RUN=1, and the port never exists or is a
plain temporary file, so no serial port is opened and nothing is written to
a board. The guard itself (explicit port, typed UPLOAD, exact
BENCH_DRY_RUN=1) is tested as it is, not relaxed."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
BENCH = HERE / "bench.sh"
TRACKED = [HERE.parent / p for p in ("firmware/door_lock.ino", "firmware/battery_estimator.h",
                                     "firmware/light_press.h",
                                     "tools/light_servo_bench/light_servo_bench.ino")]
STUB = """#!/bin/sh
printf '%s\\n' "$*" >>"$STUB_LOG"
case ${1:-} in
  compile)
    while [ $# -gt 0 ]; do [ "$1" = --build-path ] && mkdir -p "$2"; shift; done
    echo "Sketch uses 1 bytes (stub)";;
  *) echo "stub arduino-cli: refused '$1'" >&2; exit 97;;
esac
"""
# command, extra args, what is compiled first
COMMANDS = (("u2", [], "u2"), ("flash-main", [], "main"), ("u5", [], "u5"),
            ("u5", ["--cal", "1.0638", "--ratio", "2.1968"], "u5"), ("u6", [], "bench"))
NO_PORT = "/nonexistent/ttyFAKE0"


def digests():
    return [hashlib.sha256(p.read_bytes()).hexdigest() for p in TRACKED]


class BenchUploadGuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.bin, self.home, self.scratch = self.tmp / "bin", self.tmp / "home", self.tmp / "scratch"
        for d in (self.bin, self.home, self.scratch):
            d.mkdir()
        self.cli, self.log = self.bin / "arduino-cli", self.tmp / "calls.log"
        self.cli.write_text(STUB)
        self.cli.chmod(0o755)
        self.env = dict(PATH=f"{self.bin}:/usr/bin:/bin", HOME=str(self.home), TMPDIR=str(self.scratch),
                        LC_ALL="C", STUB_LOG=str(self.log))
        found = subprocess.run(["sh", "-c", "command -v arduino-cli"], env=self.env,
                               capture_output=True, text=True).stdout.strip()
        self.assertEqual(found, str(self.cli), "the stub must be the only arduino-cli bench.sh can find")
        self.before = digests()

    def bench(self, *args, answer="", dry=None, script=BENCH):
        env = dict(self.env, **({} if dry is None else {"BENCH_DRY_RUN": dry}))
        run = subprocess.run(["sh", str(script), *args], input=answer, env=env,
                             capture_output=True, text=True, timeout=60)
        calls = self.log.read_text().splitlines() if self.log.exists() else []
        self.assertFalse([c for c in calls if not c.startswith("compile ")], f"non-compile CLI call: {calls}")
        self.assertEqual(list(self.scratch.iterdir()), [], "bench.sh left a temporary directory")
        self.assertEqual(digests(), self.before, "tracked firmware changed")
        return run.returncode, run.stdout + run.stderr, calls

    def test_stub_refuses_upload_and_monitor(self):
        for verb in ("upload", "monitor", "board", "burn-bootloader"):
            run = subprocess.run([str(self.cli), verb, "-p", NO_PORT], env=self.env, capture_output=True)
            self.assertEqual(run.returncode, 97, verb)

    def test_dry_run_confirmed_prints_upload_only(self):
        for cmd, extra, label in COMMANDS:
            with self.subTest(cmd=cmd, extra=extra):
                self.log.unlink(missing_ok=True)
                rc, out, calls = self.bench(cmd, NO_PORT, *extra, answer="UPLOAD\n", dry="1")
                self.assertEqual(rc, 0, out)
                self.assertIn(f"dry run: {self.cli} upload -p {NO_PORT} --fqbn esp32:esp32:esp32 --input-dir ", out)
                self.assertRegex(out, rf"--input-dir \S+/build-{label}\n")
                self.assertNotIn("uploaded:", out)
                self.assertEqual(len(calls), 1, calls)
                if extra:
                    self.assertIn("ADC_CAL=1.0638, DIVIDER_RATIO=2.1968", out)

    def test_anything_but_upload_cancels(self):
        for cmd, extra, _ in COMMANDS:
            for answer in ("", "\n", "no\n", "upload\n", "UPLOADX\n", "y\n", " UPLOAD\n", "UPLOAD\t\n"):
                with self.subTest(cmd=cmd, answer=answer):
                    rc, out, _ = self.bench(cmd, NO_PORT, *extra, answer=answer, dry="1")
                    self.assertEqual(rc, 1, out)
                    self.assertIn("nothing uploaded", out)
                    self.assertNotIn("dry run:", out)

    def test_dry_run_monitor_prints_command_only(self):
        rc, out, calls = self.bench("monitor", NO_PORT, dry="1")
        self.assertEqual((rc, calls), (0, []), out)
        self.assertEqual(out, f"dry run: {self.cli} monitor -p {NO_PORT} -c baudrate=115200\n")

    def test_dry_run_rejects_device_as_build_input(self):
        script = self.tmp / "tools/bench.sh"
        script.parent.mkdir()
        shutil.copy(BENCH, script)
        for source in TRACKED:
            path = self.tmp / source.relative_to(HERE.parent)
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, path)
        for source in TRACKED:
            path = self.tmp / source.relative_to(HERE.parent)
            path.unlink()
            path.symlink_to(os.devnull)
            commands = ("u6",) if source.parent.name == "light_servo_bench" else ("u2", "u5", "flash-main")
            for cmd in commands:
                with self.subTest(cmd=cmd, source=source.name):
                    self.log.unlink(missing_ok=True)
                    rc, out, calls = self.bench(cmd, NO_PORT, answer="UPLOAD\n", dry="1", script=script)
                    self.assertEqual((rc, calls), (1, []), out)
                    self.assertIn("regular file", out)
            path.unlink()
            shutil.copy(source, path)

    def test_real_monitor_still_needs_existing_port_and_runs_cli(self):
        for dry in (None, "0", "yes", "1 "):
            with self.subTest(dry=dry):
                self.log.unlink(missing_ok=True)
                env = dict(self.env, **({} if dry is None else {"BENCH_DRY_RUN": dry}))
                run = subprocess.run(["sh", str(BENCH), "monitor", NO_PORT], env=env, capture_output=True, text=True)
                self.assertEqual(run.returncode, 1)
                self.assertIn("port not found", run.stdout + run.stderr)
                self.assertFalse(self.log.exists())
        port = self.tmp / "ttyFAKE0"
        port.write_bytes(b"")
        run = subprocess.run(["sh", str(BENCH), "monitor", str(port)], env=self.env, capture_output=True, text=True)
        self.assertEqual(run.returncode, 97)  # the stub CLI was really invoked and refused
        self.assertEqual(self.log.read_text(), f"monitor -p {port} -c baudrate=115200\n")

    def test_real_mode_needs_existing_port_before_any_cli_call(self):
        for dry in (None, "", "0", "yes", "true", "1 "):
            for cmd, extra, _ in COMMANDS:
                with self.subTest(dry=dry, cmd=cmd):
                    rc, out, calls = self.bench(cmd, NO_PORT, *extra, answer="UPLOAD\n", dry=dry)
                    self.assertEqual((rc, calls), (1, []), out)
                    self.assertIn("port not found", out)

    def test_port_is_required(self):
        for dry in (None, "1"):
            for cmd in ("u2", "flash-main", "u5", "u6", "monitor"):
                with self.subTest(dry=dry, cmd=cmd):
                    rc, out, calls = self.bench(cmd, answer="UPLOAD\n", dry=dry)
                    self.assertEqual((rc, calls), (1, []), out)
                    self.assertIn("serial port required", out)

    def test_real_mode_declined_never_uploads(self):
        port = self.tmp / "ttyFAKE0"  # a plain file: only its existence is checked
        port.write_bytes(b"")
        for cmd, extra, _ in COMMANDS:
            for answer in ("", "no\n"):
                with self.subTest(cmd=cmd, answer=answer):
                    rc, out, _ = self.bench(cmd, str(port), *extra, answer=answer)
                    self.assertEqual(rc, 1, out)
                    self.assertIn("nothing uploaded", out)
        self.assertEqual(port.read_bytes(), b"")

    def test_bad_u5_values_refused_before_build(self):
        for extra in (["--cal", "9"], ["--cal", "1.0;rm"], ["--ratio", ".5"], ["--cal"], ["--bogus", "1"]):
            with self.subTest(extra=extra):
                rc, out, calls = self.bench("u5", NO_PORT, *extra, answer="UPLOAD\n", dry="1")
                self.assertEqual((rc, calls), (1, []), out)
                self.assertNotIn("dry run:", out)

    def test_stray_arguments_refused_before_build(self):
        for args in (("u2", NO_PORT, "--cal", "1.0"), ("flash-main", NO_PORT, "/dev/other"),
                     ("u6", NO_PORT, "x"), ("monitor", NO_PORT, "x"), ("u1", "x"), ("doctor", "x"),
                     ("ports", "x")):
            with self.subTest(args=args):
                rc, out, calls = self.bench(*args, answer="UPLOAD\n", dry="1")
                self.assertEqual((rc, calls), (1, []), out)
                self.assertIn("argument(s)", out)
                self.assertNotIn("dry run:", out)

    def test_option_like_port_refused_before_build(self):
        for cmd in ("u2", "flash-main", "u5", "u6", "monitor"):
            for port in ("--foo", "-p", "-dash"):
                for dry in ("1", None):
                    with self.subTest(cmd=cmd, port=port, dry=dry):
                        rc, out, calls = self.bench(cmd, port, answer="UPLOAD\n", dry=dry)
                        self.assertEqual((rc, calls), (1, []), out)
                        self.assertIn("looks like an option", out)
                        self.assertNotIn("dry run:", out)


if __name__ == "__main__":
    unittest.main()
