import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ANALYZER = Path(__file__).with_name("restore_log.py")
BOOT = "[boot] 電池 0%"
SLEEP = "[sleep] deep sleep へ移行します"
TIMER = "[timer] 電池 0% / 要交換"
SKIP = "[lock] ドアが開いているため施錠しません"
POWER_ON = "rst:0x1 (POWERON_RESET),boot:0x13 (SPI_FAST_FLASH_BOOT)"
WAKE = "rst:0x5 (DEEPSLEEP_RESET),boot:0x13 (SPI_FAST_FLASH_BOOT)"
UPLOAD = ["Writing at 0x00010000... (100 %)", "Hard resetting via RTS pin..."]


class RestoreLogTest(unittest.TestCase):
    def run_analyzer(self, lines):
        return subprocess.run([sys.executable, str(ANALYZER), "-"], input="\n".join(lines),
                              capture_output=True, encoding="utf-8")

    def test_synthetic_logs(self):
        cases = (
            ("boot and sleep", [BOOT, SLEEP], 0, "COMPLETE restore"),
            ("power-on banner and upload noise", [*UPLOAD, POWER_ON, "12:00:00.5 -> " + BOOT, SLEEP], 0, "ignored 2"),
            ("dated timestamps", ["[2026-12-14 23:59:30] " + BOOT, "[2026-12-14 23:59:31] " + SLEEP], 0, "COMPLETE"),
            # Like bench_log.py: an impossible host timestamp is not an error; the serial message is kept.
            ("invalid timestamps", ["[2026-13-45 99:99:99] " + BOOT, "25:61:61 -> " + SLEEP], 0, "COMPLETE"),
            ("invalid timestamp on a stop", ["[2026-13-45 99:99:99] " + BOOT, "99:99:99 " + SLEEP, "[2026-02-30 00:00:00] " + BOOT], 3, "unexpected boot"),
            ("empty", [], 1, "expected boot, found end of capture"),
            ("no sleep", [POWER_ON, BOOT], 1, "expected sleep, found end of capture"),
            ("sleep without boot", [SLEEP], 1, "expected boot, found sleep"),
            ("boot after sleep", [SLEEP, BOOT], 3, "unexpected boot"),
            ("malformed boot", ["[boot] 電池 x%", SLEEP], 1, "expected boot, found sleep"),
            ("boot loop", [BOOT, BOOT], 3, "repeated boot without sleep"),
            ("restart after sleep", [BOOT, SLEEP, BOOT], 3, "unexpected boot"),
            ("60 s build timer wake", [BOOT, SLEEP, TIMER, SKIP, SLEEP], 3, "60 s build may still be loaded"),
            ("lock message", [BOOT, SKIP, SLEEP], 3, "unexpected lock"),
            ("wake banner", [BOOT, SLEEP, WAKE], 3, "deep-sleep wake"),
            ("repeated power-on", [POWER_ON, POWER_ON, BOOT, SLEEP], 3, "ESP32 reset"),
            ("power-on after boot", [BOOT, POWER_ON, SLEEP], 3, "ESP32 reset"),
            ("watchdog", ["rst:0x8 (TG1WDT_SYS_RESET)", BOOT, SLEEP], 3, "ESP32 reset"),
            ("brownout", [BOOT, "Brownout detector was triggered", SLEEP], 3, "reset evidence"),
        )
        for name, lines, code, message in cases:
            with self.subTest(name=name):
                run = self.run_analyzer(lines)
                self.assertEqual(run.returncode, code, run.stdout + run.stderr)
                self.assertIn(message, run.stdout)

    def test_limits_are_always_stated(self):
        for lines in ([BOOT, SLEEP], [BOOT, BOOT]):
            self.assertIn("cannot show which build is running", self.run_analyzer(lines).stdout)

    def test_works_under_isolated_mode(self):
        run = subprocess.run([sys.executable, "-I", str(ANALYZER), "-"], input=f"{BOOT}\n{SLEEP}\n",
                             capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_file_and_stdin_agree_on_bom_and_mixed_line_endings(self):
        with tempfile.TemporaryDirectory() as directory:
            saved = Path(directory) / "restore.txt"
            data = f"\ufeff{BOOT}\r\n{SLEEP}\nnoise\rRebooting...".encode()
            saved.write_bytes(data)
            for source in (str(saved), "-"):
                with self.subTest(source=source):
                    run = subprocess.run([sys.executable, str(ANALYZER), source],
                                         input=data, capture_output=True)
                    self.assertEqual(run.returncode, 3, run.stdout + run.stderr)
                    self.assertIn(b"STOP at line 4", run.stdout)
                    self.assertIn(b"ignored 1 unknown", run.stdout)

    def test_file_argument_and_unreadable_file(self):
        with tempfile.TemporaryDirectory() as directory:
            saved = Path(directory) / "restore.txt"
            saved.write_text(f"{BOOT}\n{SLEEP}\n", encoding="utf-8")
            run = subprocess.run([sys.executable, str(ANALYZER), str(saved)], capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        missing = subprocess.run([sys.executable, str(ANALYZER), "/nonexistent/restore.txt"],
                                 capture_output=True, encoding="utf-8")
        self.assertEqual(missing.returncode, 2, missing.stderr)


if __name__ == "__main__":
    unittest.main()
