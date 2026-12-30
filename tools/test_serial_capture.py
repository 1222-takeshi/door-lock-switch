"""Synthetic tests of tools/serial_capture.py (no hardware).

A stub arduino-cli on PATH records its arguments and prints canned output; the
'port' is a plain temporary file. No serial port is opened, nothing is
uploaded, and the stub refuses every subcommand except 'monitor'."""

import os
import pty
import struct
import termios
import tty
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import call, patch

import serial_capture

HERE = Path(__file__).resolve().parent
TOOL = HERE / "serial_capture.py"
STUB = """#!/bin/sh
printf '%s\\n' "$*" >>"$STUB_LOG"
[ "${1:-}" = monitor ] || { echo "stub arduino-cli: refused '$1'" >&2; exit 97; }
case ${STUB_MODE:-hang} in
  hang) printf 'one\\r\\n[boot] x\\n'; echo $$ >"$STUB_PID"; exec sleep 60;;
  partial) printf 'a\\npart'; echo $$ >"$STUB_PID"; exec sleep 60;;
  closed) printf 'one\\n'; exec >&-; exec sleep 3;;
  inherited) printf 'one\\n'; sleep 1 2>/dev/null & exit 5;;
  exit0) printf 'one\\n';;
  fail) printf 'one\\n'; exit 5;;
esac
"""
LINE = re.compile(r"\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}\] (.*)")


class SerialCaptureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.bin, self.home = self.tmp / "bin", self.tmp / "home"
        self.bin.mkdir()
        self.home.mkdir()
        self.cli, self.log, self.pid = self.bin / "arduino-cli", self.tmp / "calls.log", self.tmp / "pid"
        self.cli.write_text(STUB)
        self.cli.chmod(0o755)
        self.port, self.out = self.tmp / "ttyFAKE0", self.tmp / "cap.txt"
        self.port.write_bytes(b"")

    def run_tool(self, *args, mode="hang", path=None):
        env = dict(PATH=path or f"{self.bin}:/usr/bin:/bin", HOME=str(self.home), LC_ALL="C",
                   STUB_LOG=str(self.log), STUB_PID=str(self.pid), STUB_MODE=mode)
        run = subprocess.run([sys.executable, "-I", str(TOOL), *map(str, args)], env=env,
                             capture_output=True, text=True, timeout=60)
        calls = self.log.read_text().splitlines() if self.log.exists() else []
        return run.returncode, run.stdout + run.stderr, calls

    def capture(self, *extra, mode="hang", seconds="0.5"):
        return self.run_tool("--port", self.port, "--out", self.out, "--seconds", seconds, *extra, mode=mode)

    def test_bounded_capture_is_timestamped_and_monitor_stopped(self):
        start = time.monotonic()
        rc, out, calls = self.capture()
        self.assertEqual(rc, 0, out)
        self.assertLess(time.monotonic() - start, 15)
        self.assertEqual(calls, [f"monitor -p {self.port} -c baudrate=115200"])
        text = self.out.read_text(encoding="utf-8")
        self.assertEqual([LINE.fullmatch(l).group(1) for l in text.splitlines()], ["one", "[boot] x"])
        with self.assertRaises(ProcessLookupError):  # the stub was terminated and reaped
            os.kill(int(self.pid.read_text()), signal.SIG_DFL)
        self.assertIn("2 line(s)", out)

    def test_output_is_readable_by_bench_log(self):
        self.capture()
        sys.path.insert(0, str(HERE))
        try:
            import bench_log
        finally:
            sys.path.remove(str(HERE))
        match = bench_log.TIMESTAMP.fullmatch(self.out.read_text().splitlines()[1])
        self.assertEqual(match.group(4), "[boot] x")

    def test_partial_last_line_is_kept(self):
        rc, out, _ = self.capture(mode="partial")
        self.assertEqual(rc, 0, out)
        self.assertEqual([LINE.fullmatch(l).group(1) for l in self.out.read_text().splitlines()], ["a", "part"])

    def test_existing_output_is_never_overwritten(self):
        for kind in ("file", "dangling symlink"):
            with self.subTest(kind=kind):
                self.out.unlink(missing_ok=True)
                if kind == "file":
                    self.out.write_text("keep me")
                else:
                    self.out.symlink_to(self.tmp / "missing-target")
                rc, out, calls = self.capture()
                self.assertEqual((rc, calls), (2, []), out)
                self.assertIn("cannot create", out)
                self.assertFalse((self.tmp / "missing-target").exists())
                if kind == "file":
                    self.assertEqual(self.out.read_text(), "keep me")

    def test_port_must_be_explicit_existing_and_not_an_option(self):
        for port in ("/nonexistent/ttyFAKE0", "-p", "--help", ""):
            with self.subTest(port=port):
                rc, out, calls = self.run_tool("--port", port, "--out", self.out, "--seconds", "1")
                self.assertEqual((rc, calls), (2, []), out)
                self.assertFalse(self.out.exists())
        rc, out, calls = self.run_tool("--out", self.out, "--seconds", "1")
        self.assertEqual((rc, calls), (2, []), out)  # no auto-selection

    def test_duration_is_required_and_bounded(self):
        rc, out, calls = self.run_tool("--port", self.port, "--out", self.out)
        self.assertEqual((rc, calls), (2, []), out)
        for seconds in ("0", "-1", "nan", "inf", "3601", "abc", ""):
            with self.subTest(seconds=seconds):
                rc, out, calls = self.capture(seconds=seconds)
                self.assertEqual((rc, calls), (2, []), out)
                self.assertFalse(self.out.exists())

    def test_missing_cli_is_refused_without_creating_output(self):
        rc, out, _ = self.run_tool("--port", self.port, "--out", self.out, "--seconds", "1", path="/usr/bin:/bin")
        self.assertEqual(rc, 2, out)
        self.assertIn("arduino-cli not found", out)
        self.assertFalse(self.out.exists())

    def test_no_shell_interpretation_of_the_port(self):
        port = self.tmp / "tty;touch pwned $(id)"
        port.write_bytes(b"")
        rc, out, calls = self.run_tool("--port", port, "--out", self.out, "--seconds", "0.3")
        self.assertEqual(rc, 0, out)
        self.assertEqual(calls, [f"monitor -p {port} -c baudrate=115200"])
        self.assertFalse(Path("pwned").exists() or (self.tmp / "pwned").exists())

    def test_early_monitor_exit_is_reported(self):
        for mode in ("exit0", "fail"):
            with self.subTest(mode=mode):
                self.out.unlink(missing_ok=True)
                rc, out, _ = self.capture(mode=mode, seconds="30")
                self.assertEqual(rc, 1, out)
                self.assertIn("ended early", out)
                self.assertEqual(len(self.out.read_text().splitlines()), 1)

    def test_early_eof_does_not_wait_forever_for_monitor_exit(self):
        start = time.monotonic()
        rc, out, _ = self.capture(mode="closed", seconds="0.3")
        self.assertLess(time.monotonic() - start, 2)
        self.assertEqual(rc, 1, out)
        self.assertIn("one", self.out.read_text())

    def test_monitor_failure_is_reported_even_if_a_helper_holds_stdout(self):
        rc, out, _ = self.capture(mode="inherited", seconds="0.3")
        self.assertEqual(rc, 1, out)
        self.assertIn("exit 5", out)
        self.assertIn("one", self.out.read_text())

    def test_tty_port_is_read_directly_without_arduino_cli(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        tty.setraw(slave)  # as a real adapter: no CR/NL translation
        os.write(master, b"one\r\n[boot] x\npart")
        rc, out, calls = self.run_tool("--port", os.ttyname(slave), "--out", self.out, "--seconds", "0.5",
                                       path="/usr/bin:/bin")  # no arduino-cli at all
        self.assertEqual((rc, calls), (0, []), out)
        self.assertEqual([LINE.fullmatch(l).group(1) for l in self.out.read_text().splitlines()],
                         ["one", "[boot] x", "part"])
        self.assertIn("3 line(s)", out)

    def test_modem_lines_are_released_and_reset_is_opt_in(self):
        fd = 10
        released = struct.pack("i", termios.TIOCM_DTR | termios.TIOCM_RTS)
        with patch("serial_capture.fcntl.ioctl") as ioctl, patch("serial_capture.time.sleep") as sleep:
            serial_capture.prepare_modem_lines(fd, reset=False)
            ioctl.assert_called_once_with(fd, termios.TIOCMBIC, released)
            sleep.assert_not_called()

            ioctl.reset_mock()
            serial_capture.prepare_modem_lines(fd, reset=True)
            self.assertEqual(ioctl.call_args_list, [
                call(fd, termios.TIOCMSET, struct.pack("i", termios.TIOCM_RTS)),
                call(fd, termios.TIOCMBIC, released),
            ])
            sleep.assert_called_once_with(0.1)

    def test_unavailable_auto_reset_and_empty_direct_capture_are_reported(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        rc, output, calls = self.run_tool("--port", os.ttyname(slave), "--out", self.out,
                                          "--seconds", "0.1", "--reset", path="/usr/bin:/bin")
        self.assertEqual((rc, calls), (1, []), output)
        self.assertIn("press EN/reset", output)
        self.assertIn("no serial data", output)
        self.assertEqual(self.out.read_bytes(), b"")


if __name__ == "__main__":
    unittest.main()
