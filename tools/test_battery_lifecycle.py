"""Host tests for tools/battery_lifecycle.py."""

from decimal import Decimal
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

TOOLS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TOOLS_DIR.parent
SCRIPT = TOOLS_DIR / "battery_lifecycle.py"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import battery_lifecycle as bl  # noqa: E402


def run_cli(*args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True)


def naive_day_replay(profile, scenario, constants):
    """Literal day-by-day replay reference for cross-checking simulate_lifecycle."""
    base_daily = (
        scenario.sleep_ma * Decimal(24)
        + scenario.light_presses_per_day * constants.mah_per_light_push
        + scenario.timer_wakes_per_day * constants.mah_per_timer_wake
        + scenario.lock_cycles_per_day * constants.mah_per_lock_cycle
    )
    notify_daily = scenario.notifications_per_day * constants.mah_per_notify
    if base_daily <= 0:
        return None, None

    rest = Decimal(profile.cells) * profile.curve[0].cell_volts
    consumed = Decimal(0)
    day_low = None
    day_replace = None
    day = 0
    while day_replace is None:
        day += 1
        consumed += base_daily
        pct = bl.estimate_percent(profile, rest, Decimal(-1), consumed, constants.load_cell_min_v)
        lv = bl.level_from_percent(pct, constants.level_ok_min, constants.level_low_min)
        if day_low is None and lv != bl.Level.OK:
            day_low = day
        if lv == bl.Level.REPLACE:
            day_replace = day
            break
        if lv == bl.Level.LOW and notify_daily > 0:
            consumed += notify_daily
            pct = bl.estimate_percent(profile, rest, Decimal(-1), consumed, constants.load_cell_min_v)
            lv = bl.level_from_percent(pct, constants.level_ok_min, constants.level_low_min)
            if lv == bl.Level.REPLACE:
                day_replace = day
                break
    return day_low, day_replace


class BatteryLifecycleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.constants = bl.load_constants(ROOT_DIR)

    def test_loaded_constants_match_firmware_and_power_budget(self):
        c = self.constants
        self.assertEqual(c.alkaline.cells, 4)
        self.assertEqual(c.alkaline.capacity_mah, Decimal("2000.0"))
        self.assertEqual(len(c.alkaline.curve), 12)
        self.assertEqual(c.nimh.cells, 5)
        self.assertEqual(c.nimh.capacity_mah, Decimal("1900.0"))
        self.assertEqual(len(c.nimh.curve), 10)
        self.assertEqual(c.mah_per_light_push, Decimal("0.4"))
        self.assertEqual(c.mah_per_timer_wake, Decimal("0.3"))
        self.assertEqual(c.mah_per_notify, Decimal("1.5"))
        self.assertEqual(c.mah_per_lock_cycle, Decimal("1.0"))
        self.assertEqual(c.level_ok_min, Decimal("40.0"))
        self.assertEqual(c.level_low_min, Decimal("15.0"))
        self.assertEqual(c.load_cell_min_v, Decimal("1.00"))
        self.assertEqual(c.default_timer_wakes_per_day, Decimal("4"))

        # Confirm docs/POWER_BUDGET.md states the same placeholder event costs.
        power_doc = (ROOT_DIR / "docs/POWER_BUDGET.md").read_text(encoding="utf-8")
        expected_rows = (
            (r"\| Light press \(9 g servo\) \| ([\d.]+) \|", c.mah_per_light_push),
            (r"\| WiFi notify \(Low/Replace only\) \| ([\d.]+) \|", c.mah_per_notify),
            (r"\| Timer wake \(check only\) \| ([\d.]+) \|", c.mah_per_timer_wake),
            (r"\| Lock event \(MG946R\) \| ([\d.]+) \|", c.mah_per_lock_cycle),
        )
        for pattern, expected in expected_rows:
            match = re.search(pattern, power_doc)
            self.assertIsNotNone(match, pattern)
            self.assertEqual(Decimal(match.group(1)), expected)

    def test_mirror_matches_cpp_battery_estimator_header(self):
        # Compile a tiny host harness against firmware/battery_estimator.h and
        # verify exact parity with the Python mirror.
        harness = r"""
#include <cstdio>
#include <limits>
#include "battery_estimator.h"

static const char* lvName(battery::Level lv) {
  switch (lv) {
    case battery::Level::Ok: return "OK";
    case battery::Level::Low: return "Low";
    default: return "Replace";
  }
}

int main() {
  const battery::Profile alk = battery::alkalineAaX4Profile();
  const battery::Profile nimh = battery::nimhAaX5Profile();
  const float cellVs[] = {1.70f, 1.60f, 1.475f, 1.3875f, 1.30f, 1.05f, 0.90f};
  for (float v : cellVs) {
    std::printf("cell alk %.6f %.6f\n", v, battery::percentFromCellVolts(alk, v));
    std::printf("cell nimh %.6f %.6f\n", v, battery::percentFromCellVolts(nimh, v));
  }
  const float consumed[] = {-1.0f, 0.0f, 100.0f, 1200.0f, 1700.0f, 2000.0f, 2500.0f};
  for (float m : consumed) {
    std::printf("mah alk %.6f %.6f\n", m, battery::percentFromConsumedMah(alk, m));
    std::printf("mah nimh %.6f %.6f\n", m, battery::percentFromConsumedMah(nimh, m));
  }
  std::printf("est1 %.6f\n", battery::estimatePercent(alk, 6.00f, -1.0f, 1000.0f, 1.00f));
  std::printf("est2 %.6f\n", battery::estimatePercent(alk, 4.80f, -1.0f, 100.0f, 1.00f));
  std::printf("est3 %.6f\n", battery::estimatePercent(alk, 6.40f, 0.95f, 0.0f, 1.00f));
  std::printf("est4 %.6f\n", battery::estimatePercent(alk, 6.40f, 1.00f, 0.0f, 1.00f));
  const float pcts[] = {100.0f, 40.0f, 39.9f, 15.0f, 14.9f, 0.0f,
                        std::numeric_limits<float>::quiet_NaN()};
  for (float p : pcts) {
    std::printf("lv %.6f %s\n", p, lvName(battery::levelFromPercent(p)));
  }
  return 0;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, "check_mirror.cpp")
            exe = Path(tmp, "check_mirror")
            src.write_text(harness, encoding="utf-8")
            subprocess.run(
                ["g++", "-std=c++11", "-Wall", "-Wextra", "-I", str(ROOT_DIR / "firmware"),
                 str(src), "-o", str(exe)],
                check=True,
            )
            out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout

        profiles = {"alk": self.constants.alkaline, "nimh": self.constants.nimh}
        for line in out.strip().splitlines():
            parts = line.split()
            tag = parts[0]
            if tag == "cell":
                got = bl.percent_from_cell_volts(profiles[parts[1]], Decimal(parts[2]))
                self.assertAlmostEqual(float(got), float(parts[3]), places=4, msg=line)
            elif tag == "mah":
                got = bl.percent_from_consumed_mah(profiles[parts[1]], Decimal(parts[2]))
                self.assertAlmostEqual(float(got), float(parts[3]), places=4, msg=line)
            elif tag == "est1":
                got = bl.estimate_percent(profiles["alk"], Decimal("6.00"), Decimal("-1"), Decimal("1000"), Decimal("1.00"))
                self.assertAlmostEqual(float(got), float(parts[1]), places=4)
            elif tag == "est2":
                got = bl.estimate_percent(profiles["alk"], Decimal("4.80"), Decimal("-1"), Decimal("100"), Decimal("1.00"))
                self.assertAlmostEqual(float(got), float(parts[1]), places=4)
            elif tag == "est3":
                got = bl.estimate_percent(profiles["alk"], Decimal("6.40"), Decimal("0.95"), Decimal("0"), Decimal("1.00"))
                self.assertAlmostEqual(float(got), float(parts[1]), places=4)
            elif tag == "est4":
                got = bl.estimate_percent(profiles["alk"], Decimal("6.40"), Decimal("1.00"), Decimal("0"), Decimal("1.00"))
                self.assertAlmostEqual(float(got), float(parts[1]), places=4)
            elif tag == "lv":
                got = bl.level_from_percent(Decimal(parts[1]), self.constants.level_ok_min, self.constants.level_low_min)
                self.assertEqual(got.value, parts[2], msg=line)

    def test_mirror_nonfinite_inputs(self):
        alk = self.constants.alkaline
        for bad in (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")):
            self.assertEqual(bl.percent_from_cell_volts(alk, bad), Decimal(0))
            self.assertEqual(bl.percent_from_pack_volts(alk, bad), Decimal(0))
            self.assertEqual(bl.percent_from_consumed_mah(alk, bad), Decimal(0))
            self.assertEqual(bl.estimate_percent(alk, bad, Decimal(-1), Decimal(0), Decimal(1)), Decimal(0))
            self.assertEqual(bl.estimate_percent(alk, Decimal("6.4"), bad, Decimal(0), Decimal(1)), Decimal(0))
            self.assertEqual(bl.estimate_percent(alk, Decimal("6.4"), Decimal(1), Decimal(0), bad), Decimal(0))
            self.assertEqual(bl.estimate_percent(alk, Decimal("6.4"), Decimal(-1), Decimal(0), bad), Decimal(100))
            self.assertEqual(bl.level_from_percent(bad), bl.Level.REPLACE)

    def test_exact_level_threshold_boundaries(self):
        # Light use (2 light presses + 4 timer wakes) = 0.8 + 1.2 = 2.0 mAh/day.
        # Alkaline 2000 mAh: day 600 consumes 1200 mAh (40.0% -> OK), so Low is day 601;
        # day 850 consumes 1700 mAh (15.0% -> Low), so Replace is day 851.
        scenario = bl.Scenario("Boundary", Decimal(2), Decimal(4), Decimal(0))
        res = bl.simulate_lifecycle(self.constants.alkaline, scenario, self.constants)
        self.assertEqual(res.ok_daily_mah, Decimal("2.0"))
        self.assertEqual(res.days_to_low, 601)
        self.assertEqual(res.days_to_replace, 851)
        self.assertEqual(res.consumed_at_low, Decimal("1202.0"))
        self.assertEqual(res.consumed_at_replace, Decimal("1702.0"))

    def test_notifications_only_affect_low_to_replace(self):
        c = self.constants
        s0 = bl.Scenario("n0", Decimal(4), Decimal(4), Decimal(0))
        s1 = bl.Scenario("n1", Decimal(4), Decimal(4), Decimal(1))
        s4 = bl.Scenario("n4", Decimal(4), Decimal(4), Decimal(4))
        for profile in (c.alkaline, c.nimh):
            r0 = bl.simulate_lifecycle(profile, s0, c)
            r1 = bl.simulate_lifecycle(profile, s1, c)
            r4 = bl.simulate_lifecycle(profile, s4, c)
            # OK phase is identical regardless of Low/Replace notification rate.
            self.assertEqual(r0.days_to_low, r1.days_to_low)
            self.assertEqual(r0.days_to_low, r4.days_to_low)
            # Higher Low/Replace notification rate shortens days to Replace.
            self.assertGreater(r0.days_to_replace, r1.days_to_replace)
            self.assertGreater(r1.days_to_replace, r4.days_to_replace)

        # Verify exact Alkaline numbers for s4:
        # OK drain = 2.8 mAh/day -> day 429 reaches 1201.2 mAh (Low) + 6.0 notify = 1207.2 mAh.
        # Low drain = 8.8 mAh/day -> +56 days (day 485) = 1700.0 mAh (15.0% -> still Low);
        # day 486 crosses < 15% -> Replace.
        r4_alk = bl.simulate_lifecycle(c.alkaline, s4, c)
        self.assertEqual(r4_alk.days_to_low, 429)
        self.assertEqual(r4_alk.days_to_replace, 486)

    def test_default_scenarios_match_naive_day_replay(self):
        c = self.constants
        for sleep_ma in (Decimal(0), Decimal("0.2")):
            for scenario in bl.default_scenarios(c, sleep_ma=sleep_ma):
                for profile in (c.alkaline, c.nimh):
                    with self.subTest(scenario=scenario.name, profile=profile.key, sleep_ma=sleep_ma):
                        res = bl.simulate_lifecycle(profile, scenario, c)
                        ref_low, ref_rep = naive_day_replay(profile, scenario, c)
                        self.assertEqual(res.days_to_low, ref_low)
                        self.assertEqual(res.days_to_replace, ref_rep)

    def test_edge_scenarios(self):
        c = self.constants
        alk = c.alkaline

        # Zero base drain with notifications enabled stays OK forever (unbounded).
        zero = bl.Scenario("Zero", Decimal(0), Decimal(0), Decimal(4))
        res_zero = bl.simulate_lifecycle(alk, zero, c)
        self.assertIsNone(res_zero.days_to_low)
        self.assertIsNone(res_zero.days_to_replace)

        # Single day jumping straight past Low into Replace (2000 mAh/day).
        burst = bl.Scenario("Burst", Decimal(5000), Decimal(0), Decimal(0))
        res_burst = bl.simulate_lifecycle(alk, burst, c)
        self.assertEqual(res_burst.days_to_low, 1)
        self.assertEqual(res_burst.days_to_replace, 1)

        # Base events enter Low on day 1; same-day notifications push it to Replace on day 1.
        notify_push = bl.Scenario("NotifyPush", Decimal(3005), Decimal(0), Decimal(400))
        res_push = bl.simulate_lifecycle(alk, notify_push, c)
        self.assertEqual(res_push.days_to_low, 1)
        self.assertEqual(res_push.days_to_replace, 1)

        # Tiny standing sleep drain exercises the binary-search path (> DAY_LOOP_THRESHOLD).
        tiny = bl.Scenario("Tiny", Decimal(0), Decimal(0), Decimal(0), sleep_ma=Decimal("0.0001"))
        # 0.0001 mA * 24 h = 0.0024 mAh/day -> 1200 / 0.0024 = 500000 (OK) -> Low day 500001.
        # 1700 / 0.0024 = 708333.33... -> Replace day 708334.
        res_tiny = bl.simulate_lifecycle(alk, tiny, c)
        self.assertEqual(res_tiny.days_to_low, 500001)
        self.assertEqual(res_tiny.days_to_replace, 708334)

        # Negative programmatic input is rejected.
        with self.assertRaises(ValueError):
            bl.simulate_lifecycle(alk, bl.Scenario("Bad", Decimal(-1), Decimal(0), Decimal(0)), c)

    def test_cli_default_report_labels_and_values(self):
        out = run_cli()
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        self.assertIn("ESTIMATES ONLY", text)
        self.assertIn("placeholder event costs", text)
        self.assertIn("not measured lifetime", text)
        self.assertIn("OK >= 40%, Low >= 15%, Replace < 15%", text)
        self.assertIn("Alkaline AA x4 (2000 mAh): Low day 429, Replace day 608 (Low->Replace 179 days)", text)
        self.assertIn("Alkaline AA x4 (2000 mAh): Low day 429, Replace day 486 (Low->Replace 57 days)", text)
        self.assertIn("NiMH AA x5 (1900 mAh): Low day 408, Replace day 462 (Low->Replace 54 days)", text)
        for verdict in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(verdict, text)

    def test_cli_custom_and_options(self):
        out = run_cli("--profile", "alkaline", "--sleep-ma", "0.2",
                      "--light-presses", "4", "--timer-wakes", "4", "--notifications", "4")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Standing sleep drain: 0.2 mA (4.8 mAh/day) included.", out.stdout)
        self.assertIn("Alkaline AA x4 (2000 mAh): Low day 158, Replace day 195 (Low->Replace 37 days)", out.stdout)
        self.assertNotIn("NiMH AA x5", out.stdout)

        unbounded = run_cli("--light-presses", "0", "--timer-wakes", "0", "--notifications", "4")
        self.assertEqual(unbounded.returncode, 0, unbounded.stderr)
        self.assertIn("Low unbounded, Replace unbounded", unbounded.stdout)

    def test_cli_reports_sleep_sensitivity_for_each_scenario(self):
        out = run_cli()
        self.assertEqual(out.returncode, 0, out.stderr)
        scenarios = out.stdout.split("\nScenario: ")[1:]
        self.assertEqual(len(scenarios), 10)
        for scenario in scenarios:
            with self.subTest(scenario=scenario.splitlines()[0]):
                self.assertIn("U4 sleep-current sensitivity (analysis inputs", scenario)
                self.assertIn("Sleep input (mA) | Sleep drain (mAh/day) | Alkaline AA x4 | NiMH AA x5", scenario)
                rows = [line.strip() for line in scenario.splitlines() if re.match(r"\s+\d", line)]
                self.assertEqual([row.split(" | ")[:2] for row in rows], [
                    ["0.1", "2.4"], ["0.2", "4.8"], ["0.5", "12"], ["1.0", "24"],
                ])
        moderate_notify = next(s for s in scenarios if s.startswith("Moderate use + notify every timer wake"))
        self.assertIn("Low / Replace (days)", moderate_notify)
        self.assertIn("0.1 | 2.4 | 231 / 276 | 220 / 262", moderate_notify)
        self.assertIn("0.2 | 4.8 | 158 / 195 | 151 / 185", moderate_notify)
        self.assertIn("0.5 | 12 | 82 / 106 | 78 / 100", moderate_notify)
        self.assertIn("1.0 | 24 | 45 / 60 | 43 / 57", moderate_notify)

    def test_cli_custom_sleep_sensitivity_preserves_usage_and_profile(self):
        out = run_cli("--profile", "nimh", "--sleep-ma", "0.7", "--light-presses", "4",
                      "--notifications", "4", "--lock-cycles", "1")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("NiMH AA x5 (1900 mAh): Low day 56, Replace day 74", out.stdout)
        self.assertIn("Sleep input (mA) | Sleep drain (mAh/day) | NiMH AA x5", out.stdout)
        self.assertIn("0.2 | 4.8 | 133 / 165", out.stdout)
        self.assertNotIn("Alkaline AA x4", out.stdout)

    def test_cli_invalid_inputs_and_corrupt_root(self):
        for opt in ("--sleep-ma", "--light-presses", "--timer-wakes", "--notifications", "--lock-cycles"):
            for bad in ("-1", "abc", "nan", "inf", "1e12"):
                result = run_cli(opt, bad)
                self.assertEqual(result.returncode, 2, (opt, bad))
                self.assertIn("INVALID", result.stderr + result.stdout)
            result = run_cli(f"{opt}=-inf")
            self.assertEqual(result.returncode, 2, (opt, "-inf"))
            self.assertIn("INVALID", result.stderr + result.stdout)

        with tempfile.TemporaryDirectory() as tmp:
            missing = run_cli("--root", tmp)
            self.assertEqual(missing.returncode, 2)
            self.assertIn("INVALID", missing.stderr)

            # Threshold mismatch between header and sketch must fail with exit 2.
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_text(
                (ROOT_DIR / "firmware/battery_estimator.h").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            bad_ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8").replace(
                "LEVEL_OK_MIN  = 40.0f", "LEVEL_OK_MIN  = 50.0f", 1
            )
            (fw / "door_lock.ino").write_text(bad_ino, encoding="utf-8")
            mismatch = run_cli("--root", tmp)
            self.assertEqual(mismatch.returncode, 2)
            self.assertIn("INVALID", mismatch.stderr)


if __name__ == "__main__":
    unittest.main()
