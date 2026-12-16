import subprocess
import sys
import unittest
from pathlib import Path

ANALYZER = Path(__file__).with_name("bench_log.py")
BOOT = "[boot] 電池 0%"
SLEEP = "[sleep] deep sleep へ移行します"
TIMER = "[timer] 電池 0% / 要交換"
SKIP = "[lock] ドアが開いているため施錠しません"
UPPER = "[light] 照明スイッチを押しました：上側"
LOWER = "[light] 照明スイッチを押しました：下側"
POWER_ON = "rst:0x1 (POWERON_RESET),boot:0x13 (SPI_FAST_FLASH_BOOT)"
WAKE = "rst:0x5 (DEEPSLEEP_RESET),boot:0x13 (SPI_FAST_FLASH_BOOT)"
U2 = [BOOT, SLEEP, WAKE, "12:00:00.000 -> " + TIMER,
      "[notify] 通知は未設定のためスキップ（スタブ）", SKIP, SLEEP,
      "12:01:40.250 -> " + TIMER, SKIP, SLEEP]
DATED_U2 = [BOOT, SLEEP, "[2026-12-14 23:59:30] " + TIMER, SKIP, SLEEP,
            "[2026-12-15 00:00:30] " + TIMER, SKIP, SLEEP]
TAPS = [WAKE, UPPER, SLEEP, WAKE, LOWER, SLEEP] * 2
U3 = [POWER_ON, BOOT, SLEEP, *TAPS, POWER_ON, BOOT, SLEEP, WAKE, UPPER, SLEEP]


class BenchLogTest(unittest.TestCase):
    def test_synthetic_captures(self):
        cases = (
            ("U2 complete", "u2", U2, 0, "100.250 s"),
            ("U2 dated timestamps", "u2", DATED_U2, 0, "60.000 s (whole-second host timestamp; resolution about 1 s)"),
            ("U2 missing timestamp", "u2", [*U2[:7], TIMER, SKIP, SLEEP], 0, "unavailable"),
            ("U2 backward timestamp", "u2", [*U2[:7], "11:59:00 " + TIMER, SKIP, SLEEP], 0, "unavailable"),
            ("U2 invalid timestamp", "u2", [*U2[:7], "12:00:99 " + TIMER, SKIP, SLEEP], 0, "unavailable"),
            ("U2 incomplete", "u2", U2[:-2], 1, "expected lock skip"),
            ("lock path", "u2", [*U2, "[lock] 既に施錠済みです"], 3, "unexpected lock"),
            ("boot loop", "u2", [BOOT, BOOT], 3, "repeated boot without sleep"),
            ("U3 complete", "u3", U3, 0, "COMPLETE"),
            ("U3 from first tap", "u3", U3[3:], 0, "COMPLETE"),
            ("U3 incomplete", "u3", U3[:-2], 1, "expected light upper"),
            ("U3 misordered", "u3", [*U3[:-2], LOWER, SLEEP], 1, "found light lower"),
            ("U3 watchdog", "u3", [*U3[:4], "rst:0x8 (TG1WDT_SYS_RESET)"], 3, "reset"),
            ("U3 mid-run power-on", "u3", [*U3[:5], POWER_ON], 3, "reset"),
            ("U3 brownout", "u3", [*U3[:4], "Brownout detector was triggered"], 3, "reset"),
            ("U3 firmware restart", "u3", [*U3[:6], BOOT], 3, "unexpected boot"),
            ("U3 lock path", "u3", [*U3, SKIP], 3, "unexpected lock"),
            ("malformed and unknown", "u2", ["[boot] 電池 x%", "noise"], 1, "ignored 2"),
            ("empty", "u2", [], 1, "expected boot"),
        )
        for name, unit, lines, code, message in cases:
            with self.subTest(name=name):
                run = subprocess.run([sys.executable, str(ANALYZER), unit, "-"],
                                     input="\n".join(lines), capture_output=True, encoding="utf-8")
                self.assertEqual(run.returncode, code, run.stdout + run.stderr)
                self.assertIn(message, run.stdout)


if __name__ == "__main__":
    unittest.main()
