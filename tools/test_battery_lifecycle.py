"""Host tests for tools/battery_lifecycle.py."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
import random
import re
import struct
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


ESTIMATOR_HARNESS_HEADER = r"""
#include <cstdio>
#include <limits>
#include "battery_estimator.h"

static const char* lvName(battery::Level lv) {
  switch (lv) {
    case battery::Level::Ok: return "OK";
    case battery::Level::Low: return "Low";
    case battery::Level::Replace: return "Replace";
  }
  return "Unknown";
}
"""


def run_cli(*args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True)


def run_estimator_host(harness, input_text=None):
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp, "check_mirror.cpp")
        exe = Path(tmp, "check_mirror")
        src.write_text(ESTIMATOR_HARNESS_HEADER + harness, encoding="utf-8")
        subprocess.run(
            ["g++", "-std=c++11", "-Wall", "-Wextra", "-I", str(ROOT_DIR / "firmware"),
             str(src), "-o", str(exe)],
            check=True,
        )
        return subprocess.run(
            [str(exe)], input=input_text, capture_output=True, text=True, check=True,
        ).stdout.splitlines()


def adjacent_float32(value, radius=1):
    """Exact Decimal inputs within radius float32 steps of a nonnegative value."""
    center = struct.unpack("!I", struct.pack("!f", float(value)))[0]
    bits = (n if n >= 0 else 0x80000000 - n
            for n in range(center - radius, center + radius + 1))
    return tuple(Decimal.from_float(struct.unpack("!f", struct.pack("!I", n))[0])
                 for n in bits)


def cell_volts_at_percent(profile, percent):
    """Invert a discharge curve segment to locate a sweep center."""
    for upper, lower in zip(profile.curve, profile.curve[1:]):
        if lower.percent <= percent < upper.percent:
            fraction = (percent - lower.percent) / (upper.percent - lower.percent)
            return lower.cell_volts + fraction * (upper.cell_volts - lower.cell_volts)
    raise ValueError(f"{percent}% is outside the interpolated curve for {profile.key}")


def parity_cases(profile, constants, rng):
    """Vary one input at a time at boundaries, then sample combined inputs."""
    baseline = dict(cell=2, rest=2 * profile.cells, loaded=constants.load_cell_min_v, consumed=0,
                    capacity=profile.capacity_mah, load_min=constants.load_cell_min_v,
                    percent=100, ok_min=constants.level_ok_min, low_min=constants.level_low_min)
    nonfinite = (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity"))
    for field in baseline:
        for value in nonfinite:
            yield field, dict(baseline, **{field: value})
    for value in nonfinite:
        yield "skipped load check", dict(baseline, loaded=-1, load_min=value)

    for field in ("cell", "rest", "consumed", "capacity"):
        for value in (-1, 0):
            yield field, dict(baseline, **{field: value})
    for point in profile.curve:
        for field, boundary in (("cell", point.cell_volts), ("rest", point.cell_volts * profile.cells)):
            for value in adjacent_float32(boundary):
                yield "curve knot", dict(baseline, **{field: value})
    for value in adjacent_float32(profile.capacity_mah):
        yield "depletion", dict(baseline, consumed=value)
    for load_min in (constants.load_cell_min_v, Decimal("1.125")):
        for boundary in (Decimal(0), load_min):
            for value in adjacent_float32(boundary):
                yield "load edge", dict(baseline, loaded=value, load_min=load_min)
    for ok_min, low_min in ((constants.level_ok_min, constants.level_low_min), (60, 20)):
        for boundary in (low_min, ok_min):
            for value in adjacent_float32(boundary):
                yield "level edge", dict(baseline, percent=value, ok_min=ok_min, low_min=low_min)
    for boundary in (constants.level_low_min, constants.level_ok_min):
        consumed = profile.capacity_mah * (100 - boundary) / 100
        for value in adjacent_float32(consumed):
            yield "consumption at level edge", dict(baseline, consumed=value)
        rest_edge = profile.cells * cell_volts_at_percent(profile, boundary)
        for value in (rest_edge, *adjacent_float32(rest_edge)[::2]):
            yield "rest voltage at level edge", dict(baseline, rest=value, loaded=-1)

    event_costs = (constants.mah_per_light_push, constants.mah_per_timer_wake,
                   constants.mah_per_notify, constants.mah_per_lock_cycle)
    for index in range(256):
        # Each tuple is (light presses, timer wakes, notifications, lock cycles).
        event_limit = (0, 20, 200, 2000)[index % 4]
        counts = tuple(rng.randrange(event_limit + 1) for _ in event_costs)
        event_mah = sum(count * cost for count, cost in zip(counts, event_costs))
        sample = dict(
            baseline,
            cell=Decimal(rng.randrange(8000, 18001)) / 10000,
            rest=Decimal(rng.randrange(8000, 18001)) * profile.cells / 10000,
            loaded=Decimal(rng.randrange(-10000, 16001)) / 10000,
            capacity=Decimal(rng.randrange(250, 5001)),
            percent=Decimal(rng.randrange(-1000, 11001)) / 100,
        )
        yield "random direct consumption", dict(sample, consumed=Decimal(rng.randrange(-1000, 100001)) / 10)
        yield f"random event counts {counts}", dict(sample, consumed=event_mah)


def naive_day_replay(profile, scenario, constants):
    """Literal day-by-day replay reference for cross-checking simulate_lifecycle."""
    base_daily = (
        scenario.sleep_ma * Decimal(24)
        + scenario.divider_drain_ma * Decimal(24)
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
        divider_doc = re.search(
            r"Divider standing current is about (\d+) uA by design \((\d+) kohm total\)",
            power_doc,
        )
        self.assertIsNotNone(divider_doc)
        self.assertEqual(Decimal(divider_doc.group(1)), Decimal(27))
        self.assertEqual(Decimal(divider_doc.group(2)), Decimal(220))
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
        profiles = {"alk": self.constants.alkaline, "nimh": self.constants.nimh}
        for line in run_estimator_host(harness):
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

    def test_seeded_estimator_parity(self):
        harness = r"""
int main() {
  const battery::Profile profiles[] = {
      battery::alkalineAaX4Profile(), battery::nimhAaX5Profile()};
  unsigned profileIndex;
  float cell, rest, loaded, consumed, capacity, loadMin, percent, okMin, lowMin;
  int fields;
  while ((fields = std::scanf("%u %f %f %f %f %f %f %f %f %f", &profileIndex,
                              &cell, &rest, &loaded, &consumed, &capacity,
                              &loadMin, &percent, &okMin, &lowMin)) == 10) {
    auto profile = profiles[profileIndex];
    profile.capacityMah = capacity;
    const float estimate = battery::estimatePercent(profile, rest, loaded, consumed, loadMin);
    const int digits = std::numeric_limits<float>::max_digits10;
    std::printf("%.*g %.*g %.*g %.*g %s %s\n",
                digits, battery::percentFromCellVolts(profile, cell),
                digits, battery::percentFromPackVolts(profile, rest),
                digits, battery::percentFromConsumedMah(profile, consumed),
                digits, estimate,
                lvName(battery::levelFromPercent(percent, okMin, lowMin)),
                lvName(battery::levelFromPercent(estimate, okMin, lowMin)));
  }
  return fields == EOF ? 0 : 1;
}
"""
        profiles = (self.constants.alkaline, self.constants.nimh)
        seed = 223
        rng = random.Random(seed)
        cases = [(index, label, values) for index, profile in enumerate(profiles)
                 for label, values in parity_cases(profile, self.constants, rng)]
        fields = ("cell", "rest", "loaded", "consumed", "capacity", "load_min",
                  "percent", "ok_min", "low_min")
        rows = [" ".join(str(value) for value in (index, *(values[key] for key in fields)))
                for index, _, values in cases]
        output = run_estimator_host(harness, "\n".join(rows) + "\n")
        self.assertEqual(len(output), len(cases))

        for case_index, ((index, label, v), line) in enumerate(zip(cases, output)):
            profile = replace(profiles[index], capacity_mah=v["capacity"])
            cell, pack, count, estimate, level, estimate_level = line.split()
            python_estimate = bl.estimate_percent(profile, v["rest"], v["loaded"],
                                                  v["consumed"], v["load_min"])
            checks = (
                ("cell percent", bl.percent_from_cell_volts(profile, v["cell"]), cell),
                ("pack percent", bl.percent_from_pack_volts(profile, v["rest"]), pack),
                ("consumed percent", bl.percent_from_consumed_mah(profile, v["consumed"]), count),
                ("estimated percent", python_estimate, estimate),
            )
            with self.subTest(seed=seed, case=case_index, profile=profile.key, source=label):
                repro = f"inputs {dict(zip(fields, rows[case_index].split()[1:]))}"
                for name, python_value, firmware_value in checks:
                    # C++ interpolates in binary32 and Python uses Decimal.
                    self.assertAlmostEqual(float(python_value), float(firmware_value), delta=0.0001,
                                           msg=f"{name}: {repro}")
                self.assertEqual(bl.level_from_percent(v["percent"], v["ok_min"], v["low_min"]).value,
                                 level, msg=f"level: {repro}")
                self.assertEqual(bl.level_from_percent(python_estimate, v["ok_min"], v["low_min"]).value,
                                 estimate_level,
                                 msg=f"estimated level (Python {python_estimate}%, firmware {estimate}%): {repro}")

    def test_dense_loaded_voltage_classification_parity(self):
        harness = r"""
int main() {
  const battery::Profile profiles[] = {
      battery::alkalineAaX4Profile(), battery::nimhAaX5Profile()};
  unsigned profileIndex;
  float rest, loaded, loadMin;
  int fields;
  while ((fields = std::scanf("%u %f %f %f", &profileIndex, &rest, &loaded, &loadMin)) == 4) {
    const float estimate = battery::estimatePercent(profiles[profileIndex], rest, loaded,
                                                    0.0f, loadMin);
    std::puts(lvName(battery::levelFromPercent(estimate)));
  }
  return fields == EOF ? 0 : 1;
}
"""
        c = self.constants
        profiles = (c.alkaline, c.nimh)
        edges = ((c.level_ok_min, bl.Level.LOW, bl.Level.OK),
                 (c.level_low_min, bl.Level.REPLACE, bl.Level.LOW))
        radius = 128
        load_window = adjacent_float32(c.load_cell_min_v, radius)
        sweeps = []
        for index, profile in enumerate(profiles):
            for edge, below, above in edges:
                edge_window = adjacent_float32(cell_volts_at_percent(profile, edge), radius)
                # With zero sag, rest pack voltage tracks loaded cell voltage.
                # Zero consumption isolates the voltage-based classification.
                curve_points = [(loaded * profile.cells, loaded) for loaded in edge_window]
                sweeps.append((index, edge, (below, above), curve_points))
                # Under load, voltage only gates the rest-based estimate. Sweep
                # that cutoff with rest voltage on each side of the level edge.
                for rest, rest_level in ((curve_points[0][0], below), (curve_points[-1][0], above)):
                    load_points = [(rest, loaded) for loaded in load_window]
                    sweeps.append((index, edge, (bl.Level.REPLACE, rest_level), load_points))

        # 257 consecutive float32 values x 3 sweeps x 2 edges x 2 profiles = 3084 points.
        rows = [f"{index} {rest} {loaded} {c.load_cell_min_v}\n"
                for index, _, _, points in sweeps for rest, loaded in points]
        output = run_estimator_host(harness, "".join(rows))
        self.assertEqual(len(output), len(rows))
        levels = iter(output)
        for index, edge, (first, last), points in sweeps:
            profile = profiles[index]
            firmware_levels = [next(levels) for _ in points]
            with self.subTest(profile=profile.key, edge=edge, span=(points[0], points[-1])):
                self.assertEqual((firmware_levels[0], firmware_levels[-1]), (first.value, last.value))
            for (rest, loaded), firmware_level in zip(points, firmware_levels):
                with self.subTest(profile=profile.key, edge=edge, rest=rest, loaded=loaded):
                    percent = bl.estimate_percent(profile, rest, loaded, 0, c.load_cell_min_v)
                    python_level = bl.level_from_percent(percent, c.level_ok_min, c.level_low_min)
                    self.assertEqual(python_level.value, firmware_level, f"Python estimate {percent}%")

    def test_dense_loaded_voltage_computation_parity(self):
        harness = r"""
int main() {
  const battery::Profile profiles[] = {
      battery::alkalineAaX4Profile(), battery::nimhAaX5Profile()};
  unsigned profileIndex;
  float restPack, loadedPack, loadMin;
  int fields;
  while ((fields = std::scanf("%u %f %f %f", &profileIndex, &restPack,
                              &loadedPack, &loadMin)) == 4) {
    const auto& profile = profiles[profileIndex];
    // Match the pack-to-cell conversion of a measured reading in door_lock.ino.
    const float loadedCell = loadedPack >= 0.0f ? loadedPack / profile.cells : -1.0f;
    const float percent = battery::estimatePercent(profile, restPack, loadedCell, 0.0f, loadMin);
    std::printf("%a %a\n", loadedCell, percent);
  }
  return fields == EOF ? 0 : 1;
}
"""
        c = self.constants
        cases = []
        rows = []
        for index, profile in enumerate((c.alkaline, c.nimh)):
            pack_drop = bl.ASSUMED_LOAD_DROP_CELL_V * profile.cells
            # 1 mV steps from 4 x 0.90 V to 5 x 1.70 V bracket both curves
            # and both load cutoffs, including the U5 measurement points.
            for millivolts in range(3600, 8501):
                rest_pack = Decimal(millivolts) / 1000
                loaded_pack = max(Decimal(0), rest_pack - pack_drop)
                cases.append((profile, rest_pack, loaded_pack))
                rows.append(f"{index} {rest_pack} {loaded_pack} {c.load_cell_min_v}\n")

        output = run_estimator_host(harness, "".join(rows))
        self.assertEqual(len(output), len(cases))
        for (profile, rest_pack, loaded_pack), line in zip(cases, output):
            cpp_loaded, cpp_percent = map(float.fromhex, line.split())
            loaded = bl._assumed_loaded_cell_volts(profile, rest_pack)
            percent = bl.estimate_percent(profile, rest_pack, loaded, 0, c.load_cell_min_v)
            with self.subTest(profile=profile.key, rest_pack=rest_pack, loaded_pack=loaded_pack):
                # The measured pack input rounds before the C++ division.
                self.assertIn(Decimal.from_float(cpp_loaded), adjacent_float32(loaded),
                              f"loaded V/cell: Python {loaded}, C++ {cpp_loaded:.9g}")
                self.assertEqual(float(percent), cpp_percent,
                                 f"remaining percent at {loaded} V/cell in Python, "
                                 f"{cpp_loaded:.9g} V/cell in C++")

    def test_seeded_long_run_consumption_parity(self):
        harness = r"""
int main() {
  const battery::Profile profiles[] = {
      battery::alkalineAaX4Profile(), battery::nimhAaX5Profile()};
  float consumed[] = {0.0f, 0.0f};
  float lightCost, timerCost, notifyCost, loadMin;
  if (std::scanf("%f %f %f %f", &lightCost, &timerCost, &notifyCost, &loadMin) != 4) {
    return 1;
  }
  char event;
  int checkpoint, fields;
  while ((fields = std::scanf(" %c %d", &event, &checkpoint)) == 2) {
    for (unsigned i = 0; i < 2; ++i) {
      const auto& profile = profiles[i];
      const float rest = profile.cells * profile.curve[0].cellVolts;
      consumed[i] += event == 'L' ? lightCost : timerCost;
      if (event == 'N') {
        const float pct = battery::estimatePercent(profile, rest, -1.0f, consumed[i], loadMin);
        if (battery::levelFromPercent(pct) != battery::Level::Ok) {
          consumed[i] += notifyCost;
        }
      }
      if (checkpoint) {
        const float pct = battery::estimatePercent(profile, rest, -1.0f, consumed[i], loadMin);
        std::printf("%a %a %s\n", consumed[i], pct, lvName(battery::levelFromPercent(pct)));
      }
    }
  }
  return fields == EOF ? 0 : 1;
}
"""
        c = self.constants
        profiles = (c.alkaline, c.nimh)
        seed = 307
        rng = random.Random(seed)
        event_count = 6000
        # L is a light press, T is a timer wake, and N is a timer wake with a
        # configured notification that reaches the charge accounting step if eligible.
        events = [rng.choice("LTN") for _ in range(event_count)]
        checkpoints = {1, event_count, *range(64, event_count, 64)}
        rows = [f"{c.mah_per_light_push} {c.mah_per_timer_wake} {c.mah_per_notify} {c.load_cell_min_v}"]
        rows.extend(f"{event} {int(step in checkpoints)}" for step, event in enumerate(events, 1))
        output = run_estimator_host(harness, "\n".join(rows) + "\n")
        self.assertEqual(len(output), len(checkpoints) * len(profiles))
        firmware = iter(output)

        light_cost, timer_cost, notify_cost = map(
            bl._float32, (c.mah_per_light_push, c.mah_per_timer_wake, c.mah_per_notify),
        )
        consumed = [0.0 for _ in profiles]
        seen_levels = [set() for _ in profiles]
        # Use full rest voltage and skip the load gate to isolate consumption.
        rest_volts = [profile.cells * profile.curve[0].cell_volts for profile in profiles]
        for step, event in enumerate(events, 1):
            for i, (profile, rest) in enumerate(zip(profiles, rest_volts)):
                cost = light_cost if event == "L" else timer_cost
                consumed[i] = bl._float32(consumed[i] + cost)
                if event == "N":
                    percent = bl.estimate_percent(profile, rest, -1, consumed[i], c.load_cell_min_v)
                    if bl.level_from_percent(percent, c.level_ok_min, c.level_low_min) != bl.Level.OK:
                        consumed[i] = bl._float32(consumed[i] + notify_cost)
                if step in checkpoints:
                    percent = bl.estimate_percent(profile, rest, -1, consumed[i], c.load_cell_min_v)
                    level = bl.level_from_percent(percent, c.level_ok_min, c.level_low_min)
                    seen_levels[i].add(level)
                    cpp_mah, cpp_percent, cpp_level = next(firmware).split()
                    with self.subTest(seed=seed, step=step, event=event, profile=profile.key):
                        self.assertEqual(consumed[i], float.fromhex(cpp_mah), "consumed mAh")
                        self.assertEqual(float(percent), float.fromhex(cpp_percent), "remaining percent")
                        self.assertEqual(level.value, cpp_level)

        for profile, levels in zip(profiles, seen_levels):
            self.assertEqual(levels, set(bl.Level), profile.key)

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

    def test_self_discharge_drains_each_profile_through_both_phases(self):
        c = self.constants
        standby = bl.Scenario("Standby", Decimal(0), Decimal(0), Decimal(0))
        for profile, rate, daily, days in (
            (c.alkaline, "3", "2", (601, 851)),
            (c.nimh, "6", "3.8", (301, 426)),
        ):
            with self.subTest(profile=profile.key):
                baseline = bl.simulate_lifecycle(profile, standby, c)
                self.assertIsNone(baseline.days_to_low)
                self.assertIsNone(baseline.days_to_replace)

                assumed = replace(profile, self_discharge_pct_per_month=Decimal(rate))
                result = bl.simulate_lifecycle(assumed, standby, c)
                self.assertEqual(result.ok_daily_mah, Decimal(daily))
                self.assertEqual(result.low_daily_mah, Decimal(daily))
                self.assertEqual((result.days_to_low, result.days_to_replace), days)

                active = replace(standby, light_presses_per_day=Decimal(4),
                                 timer_wakes_per_day=Decimal(4), sleep_ma=Decimal("0.2"),
                                 notifications_per_day=Decimal(1))
                combined = bl.simulate_lifecycle(assumed, active, c)
                self.assertEqual(combined.ok_daily_mah, Decimal(daily) + Decimal("7.6"))
                self.assertEqual(combined.low_daily_mah, Decimal(daily) + Decimal("9.1"))

        tiny = replace(c.alkaline, self_discharge_pct_per_month=Decimal("3e-30"))
        result = bl.simulate_lifecycle(tiny, standby, c)
        self.assertEqual(result.ok_daily_mah, Decimal("2e-30"))
        self.assertGreater(result.days_to_low, 600 * 10**30)
        self.assertLess(result.days_to_replace, 851 * 10**30)

    def test_self_discharge_input_validation(self):
        c = self.constants
        scenario = bl.default_scenarios(c)[0]
        for bad in ("-1", "100.1", "NaN", "Infinity"):
            with self.subTest(bad=bad):
                profile = replace(c.alkaline, self_discharge_pct_per_month=Decimal(bad))
                with self.assertRaisesRegex(ValueError, "self_discharge_pct_per_month"):
                    bl.simulate_lifecycle(profile, scenario, c)

                for key in ("alkaline", "nimh"):
                    option = f"--{key}-self-discharge-pct-per-month"
                    out = run_cli(option, bad)
                    self.assertEqual(out.returncode, 2, out.stderr)
                    self.assertIn(f"INVALID: {option}", out.stderr)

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

    def test_divider_standing_drain_matches_documented_design_values(self):
        divider_ma = bl.divider_standing_drain_ma()
        divider_daily_mah = divider_ma * Decimal(24)
        self.assertAlmostEqual(float(divider_ma), 6.0 / 220000.0 * 1000.0, places=12)
        self.assertAlmostEqual(float(divider_ma * 1000), 27.27, places=2)
        self.assertAlmostEqual(float(divider_daily_mah), 6.0 / 220000.0 * 1000.0 * 24.0, places=12)
        self.assertEqual((bl.DIVIDER_TOP_OHM + bl.DIVIDER_BOTTOM_OHM) / bl.DIVIDER_BOTTOM_OHM,
                         Decimal("2.20"))

    def test_divider_component_adds_separate_drain_and_zero_preserves_nominal(self):
        c = self.constants
        base = bl.Scenario("Divider test", Decimal(2), Decimal(4), Decimal(1),
                           sleep_ma=Decimal("0.2"))
        zero = replace(base, divider_drain_ma=Decimal(0))
        baseline = bl.simulate_lifecycle(c.alkaline, base, c)
        explicit_zero = bl.simulate_lifecycle(c.alkaline, zero, c)
        self.assertEqual(explicit_zero, baseline)

        divider_ma = bl.divider_standing_drain_ma()
        with_divider = replace(base, divider_drain_ma=divider_ma)
        result = bl.simulate_lifecycle(c.alkaline, with_divider, c)
        expected_ok = baseline.ok_daily_mah + divider_ma * Decimal(24)
        self.assertEqual(result.ok_daily_mah, expected_ok)
        self.assertEqual(result.low_daily_mah, baseline.low_daily_mah + divider_ma * Decimal(24))
        self.assertLess(result.days_to_low, baseline.days_to_low)
        self.assertLess(result.days_to_replace, baseline.days_to_replace)

        # The divider and sleep components are additive standing drains.
        standby = bl.Scenario("Standby", Decimal(0), Decimal(0), Decimal(0))
        sleep_only = replace(standby, sleep_ma=Decimal("0.2"))
        divider_only = replace(standby, divider_drain_ma=divider_ma)
        combined = replace(standby, sleep_ma=Decimal("0.2"), divider_drain_ma=divider_ma)
        sleep_result = bl.simulate_lifecycle(c.alkaline, sleep_only, c)
        divider_result = bl.simulate_lifecycle(c.alkaline, divider_only, c)
        combined_result = bl.simulate_lifecycle(c.alkaline, combined, c)
        self.assertEqual(combined_result.ok_daily_mah,
                         sleep_result.ok_daily_mah + divider_result.ok_daily_mah)

        for bad in (Decimal("-0.01"), Decimal("NaN"), Decimal("Infinity")):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, "divider_drain_ma"):
                    bl.simulate_lifecycle(c.alkaline, replace(base, divider_drain_ma=bad), c)

    def test_cli_divider_line_and_u4_split(self):
        out = run_cli("--profile", "alkaline", "--sleep-ma", "0.2")
        self.assertEqual(out.returncode, 0, out.stderr)
        scenario = out.stdout.split("\nScenario: ")[1]
        self.assertIn("U4 sleep-current sensitivity (analysis inputs", scenario)
        self.assertIn("Divider standing drain (analysis estimate", scenario)
        self.assertIn("120k+100k = 220k", scenario)
        self.assertIn("ratio 2.20", scenario)
        self.assertIn("6 V nominal", scenario)
        self.assertIn("0.0272727 mA | 0.654545 mAh/day", scenario)
        self.assertIn("excluded (pass --divider-drain to include)", scenario)
        self.assertIn("Divider/board split (analysis estimate)", scenario)
        self.assertIn("divider share 0.0272727 mA (0.654545 mAh/day)", scenario)
        self.assertIn("board share 0.1727273 mA (4.145455 mAh/day)", scenario)
        self.assertIn("total 0.2 mA (4.8 mAh/day)", scenario)

        below_estimate = run_cli("--sleep-ma", "0.01", "--timer-wakes", "0")
        self.assertEqual(below_estimate.returncode, 0, below_estimate.stderr)
        self.assertIn("Divider/board split unavailable for sleep input 0.01 mA", below_estimate.stdout)
        self.assertNotIn("board share", below_estimate.stdout)

    def test_cli_divider_component_enable_disable_and_zero(self):
        baseline = run_cli()
        zero = run_cli("--divider-drain-ma", "0")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(zero.returncode, 0, zero.stderr)
        self.assertEqual(zero.stdout, baseline.stdout)
        zero_override = run_cli("--divider-drain", "--divider-drain-ma", "0")
        self.assertEqual(zero_override.returncode, 0, zero_override.stderr)
        self.assertEqual(zero_override.stdout, baseline.stdout)

        enabled = run_cli("--profile", "alkaline", "--divider-drain",
                          "--light-presses", "0", "--timer-wakes", "0", "--notifications", "0")
        self.assertEqual(enabled.returncode, 0, enabled.stderr)
        scenario = enabled.stdout.split("\nScenario: ")[1]
        self.assertIn("Divider standing drain (analysis estimate", scenario)
        self.assertIn("included separately", scenario)
        self.assertIn("Divider/board split (analysis estimate): divider share 0.0272727 mA", scenario)
        self.assertIn("board share 0 mA", scenario)
        self.assertIn("total 0.0272727 mA", scenario)
        expected = bl.simulate_lifecycle(
            self.constants.alkaline,
            bl.Scenario("Divider only", Decimal(0), Decimal(0), Decimal(0),
                        divider_drain_ma=bl.divider_standing_drain_ma()),
            self.constants,
        )
        self.assertIn(
            f"Alkaline AA x4 (2000 mAh): Low day {expected.days_to_low}, "
            f"Replace day {expected.days_to_replace}",
            enabled.stdout,
        )

        combined = run_cli("--profile", "alkaline", "--sleep-ma", "0.2", "--divider-drain",
                           "--light-presses", "0", "--timer-wakes", "0", "--notifications", "0")
        self.assertEqual(combined.returncode, 0, combined.stderr)
        self.assertIn("Divider/board split (analysis estimate): divider share 0.0272727 mA", combined.stdout)
        self.assertIn("board share 0.2 mA (4.8 mAh/day)", combined.stdout)
        self.assertIn("total 0.2272727 mA (5.454545 mAh/day)", combined.stdout)
        self.assertIn("Board sleep input (mA) | Total standing drain incl. divider (mAh/day)", combined.stdout)
        self.assertIn("0.2 | 5.454545 | 221 / 312", combined.stdout)

        custom = run_cli("--divider-drain-ma", "0.05", "--light-presses", "0", "--timer-wakes", "0")
        self.assertEqual(custom.returncode, 0, custom.stderr)
        self.assertIn("Divider standing drain component (custom analysis input): 0.05 mA | 1.2 mAh/day",
                      custom.stdout)
        self.assertIn("nominal estimate 0.0272727 mA", custom.stdout)

    def test_cli_self_discharge_report_and_sleep_sensitivity(self):
        out = run_cli("--timer-wakes", "0", "--alkaline-self-discharge-pct-per-month", "3",
                      "--nimh-self-discharge-pct-per-month", "6")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Self-discharge assumptions (analysis inputs", out.stdout)
        self.assertIn("Alkaline AA x4: 3%/month (2 mAh/day)", out.stdout)
        self.assertIn("NiMH AA x5: 6%/month (3.8 mAh/day)", out.stdout)
        self.assertIn("Alkaline AA x4 daily drain (placeholder estimate): OK phase 2 mAh/day", out.stdout)
        self.assertIn("NiMH AA x5 daily drain (placeholder estimate): OK phase 3.8 mAh/day", out.stdout)
        self.assertIn("Alkaline AA x4 (2000 mAh): Low day 601, Replace day 851", out.stdout)
        self.assertIn("NiMH AA x5 (1900 mAh): Low day 301, Replace day 426", out.stdout)
        self.assertIn("0.2 | 4.8 | 177 / 251 | 133 / 188", out.stdout)

    def test_cli_explicit_zero_self_discharge_matches_default(self):
        for args in ((), ("--sleep-ma", "0.2")):
            baseline = run_cli(*args)
            zero = run_cli(*args, "--alkaline-self-discharge-pct-per-month", "0",
                           "--nimh-self-discharge-pct-per-month", "0")
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            self.assertEqual(zero.returncode, 0, zero.stderr)
            self.assertEqual(zero.stdout, baseline.stdout)

    def test_cli_temperature_derating_compares_profiles_and_seasons(self):
        out = run_cli("--light-presses", "0", "--sleep-ma", "0.2",
                      "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
                      "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Temperature derating assumptions (analysis inputs, not measurements)", out.stdout)
        self.assertIn("Alkaline AA x4: 20% at 0 °C, 5% at 40 °C", out.stdout)
        self.assertIn("NiMH AA x5: 10% at 0 °C, 3% at 40 °C", out.stdout)
        self.assertIn("Profile | Nominal (20–25 °C) | Winter (0 °C) | Summer (40 °C)", out.stdout)
        self.assertIn("Alkaline AA x4 | 201 / 284 | 161 / 227 | 191 / 270", out.stdout)
        self.assertIn("NiMH AA x5 | 191 / 270 | 172 / 243 | 185 / 262", out.stdout)
        self.assertIn("0.2 | 4.8 | 201 / 284 | 191 / 270", out.stdout)

    def test_cli_temperature_derating_preserves_nominal_self_discharge(self):
        out = run_cli("--timer-wakes", "0", "--alkaline-self-discharge-pct-per-month", "3",
                      "--derating-alkaline-pct-at-0c", "20")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Alkaline AA x4: 3%/month (2 mAh/day)", out.stdout)
        self.assertIn("Alkaline AA x4 | 601 / 851 | 481 / 681 | 601 / 851", out.stdout)
        self.assertIn("NiMH AA x5 | " + " | ".join(["unbounded / unbounded"] * 3), out.stdout)

    def test_cli_zero_derating_and_unselected_profile_preserve_output(self):
        args = ("--profile", "nimh", "--sleep-ma", "0.2", "--divider-drain",
                "--nimh-self-discharge-pct-per-month", "1.25")
        baseline = run_cli(*args)
        zero = run_cli(*args, "--derating-nimh-pct-at-0c", "0", "--derating-nimh-pct-at-40c", "0",
                       "--derating-alkaline-pct-at-0c", "20")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(zero.returncode, 0, zero.stderr)
        self.assertEqual(zero.stdout, baseline.stdout)

    def test_cli_combined_spread_uses_documented_assumptions_for_every_scenario(self):
        baseline = run_cli()
        spread = run_cli("--combined-spread")
        self.assertEqual(spread.returncode, 0, spread.stderr)
        report, combined = spread.stdout.split("\nCombined adverse/favourable spread", 1)
        table, margin = combined.split("\n\nNominal-to-adverse margin", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("estimates only", table)
        self.assertIn("1.0 mA board sleep", table)
        self.assertIn("0.0272727 mA estimated divider drain", table)
        self.assertIn("0.1 mA total sleep", table)
        self.assertIn("0.25%/month", table)
        self.assertIn("1.25%/month", table)
        self.assertIn("Profile | Adverse | Nominal | Favourable", table)

        c = self.constants
        expected_rows = []
        for scenario in bl.default_scenarios(c):
            for profile, monthly, winter, summer in (
                (c.alkaline, Decimal("0.25"), Decimal(20), Decimal(5)),
                (c.nimh, Decimal("1.25"), Decimal(10), Decimal(3)),
            ):
                adverse = bl.simulate_lifecycle(
                    replace(profile, self_discharge_pct_per_month=monthly),
                    replace(scenario, sleep_ma=max(bl.SLEEP_SENSITIVITY_MA),
                            divider_drain_ma=bl.divider_standing_drain_ma()),
                    c, temperature_derating_pct=winter,
                )
                nominal = bl.simulate_lifecycle(profile, scenario, c)
                favourable = bl.simulate_lifecycle(
                    profile, replace(scenario, sleep_ma=min(bl.SLEEP_SENSITIVITY_MA)),
                    c, temperature_derating_pct=summer,
                )
                days = [f"{r.days_to_low} / {r.days_to_replace}" for r in (adverse, nominal, favourable)]
                expected_rows.append(" | ".join((scenario.name, profile.label, *days)))
        rows = [line.strip() for line in table.splitlines() if " / " in line and " | " in line]
        self.assertEqual(rows, expected_rows)
        self.assertIn("estimates only", margin)
        self.assertIn("30 days per month", margin)
        margin_rows = [line.strip() for line in margin.splitlines() if " | " in line]
        expected_margins = ["Scenario | Profile | Low margin | Replace margin"]
        for row in rows:
            scenario, profile, adverse, nominal, _ = row.split(" | ")
            adverse_days = map(int, adverse.split(" / "))
            nominal_days = map(int, nominal.split(" / "))
            shifts = [n - a for a, n in zip(adverse_days, nominal_days)]
            cells = [f"{days / bl.SELF_DISCHARGE_MONTH_DAYS:+.2f} months ({days:+d} days)"
                     for days in shifts]
            expected_margins.append(" | ".join((scenario, profile, *cells)))
        self.assertEqual(margin_rows, expected_margins)

    def test_cli_combined_spread_keeps_custom_usage_and_nominal_options(self):
        args = ("--profile", "nimh", "--timer-wakes", "0", "--light-presses", "0",
                "--notifications", "4", "--derating-nimh-pct-at-0c", "20")
        spread = run_cli(*args, "--combined-spread")
        self.assertEqual(spread.returncode, 0, spread.stderr)
        report, table = spread.stdout.split("\nCombined adverse/favourable spread", 1)
        self.assertEqual(report, run_cli(*args).stdout)
        self.assertIn("Custom scenario | NiMH AA x5 |", table)
        self.assertIn("| unbounded / unbounded |", table)
        self.assertIn("Custom scenario | NiMH AA x5 | n/a | n/a", table)
        self.assertNotIn("Alkaline AA x4", table)

    def test_cli_combined_spread_margin_preserves_zero_and_negative_differences(self):
        for options, expected in (
            (("--sleep-ma", "2"), "-0.57 months (-17 days) | -0.80 months (-24 days)"),
            (("--light-presses", "1000000"), "+0.00 months (+0 days) | +0.00 months (+0 days)"),
        ):
            with self.subTest(options=options):
                spread = run_cli("--combined-spread", "--profile", "nimh", "--timer-wakes", "0", *options)
                self.assertEqual(spread.returncode, 0, spread.stderr)
                self.assertIn(f"Custom scenario | NiMH AA x5 | {expected}", spread.stdout)

    def test_cli_usage_patterns_appends_estimates_for_both_profiles(self):
        baseline = run_cli()
        usage = run_cli("--usage-patterns")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(usage.returncode, 0, usage.stderr)
        report, table = usage.stdout.split("\nUsage pattern sensitivity", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("estimates only, based on placeholder event costs", table)
        self.assertIn("Low / Replace (days)", table)
        self.assertIn("4 timer wakes/day", table)
        rows = [line.strip() for line in table.splitlines() if " | " in line]
        self.assertEqual(rows, [
            "Usage pattern | Alkaline AA x4 | NiMH AA x5",
            "Idle (timer only, notify off) | 1001 / 1417 | 951 / 1346",
            "Light use (2 presses/day, notify off) | 601 / 851 | 571 / 808",
            "Moderate use (4 presses/day, notify off) | 429 / 608 | 408 / 577",
            "Heavy use (10 presses/day, notify off) | 231 / 327 | 220 / 311",
        ])

    def test_cli_usage_patterns_reuses_parsed_costs_and_nominal_inputs(self):
        c = self.constants
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, replacements = re.subn(r"(MAH_PER_LIGHT_PUSH\s*=\s*)[\d.]+f", r"\g<1>2.0f", ino)
            self.assertEqual(replacements, 1)
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            args = ("--root", tmp, "--profile", "nimh", "--sleep-ma", "0.2", "--divider-drain",
                    "--nimh-self-discharge-pct-per-month", "1.25", "--derating-nimh-pct-at-0c", "20",
                    "--timer-wakes", "0", "--light-presses", "100", "--notifications", "4",
                    "--lock-cycles", "2", "--combined-spread")
            baseline = run_cli(*args)
            usage = run_cli(*args, "--usage-patterns")

        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(usage.returncode, 0, usage.stderr)
        report, table = usage.stdout.split("\nUsage pattern sensitivity", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("Usage pattern | NiMH AA x5", table)
        self.assertNotIn("Alkaline AA x4", table)
        profile = replace(c.nimh, self_discharge_pct_per_month=Decimal("1.25"))
        scenario = bl.Scenario("Moderate", Decimal(4), c.default_timer_wakes_per_day, Decimal(0),
                               sleep_ma=Decimal("0.2"), divider_drain_ma=bl.divider_standing_drain_ma())
        expected = bl.simulate_lifecycle(profile, scenario, replace(c, mah_per_light_push=Decimal("2.0")))
        self.assertIn(f"Moderate use (4 presses/day, notify off) | "
                      f"{expected.days_to_low} / {expected.days_to_replace}", table)

    def test_cli_profile_compare_appends_both_profiles_using_existing_inputs(self):
        args = ("--profile", "alkaline", "--sleep-ma", "0.2", "--divider-drain-ma", "0.05",
                "--light-presses", "4", "--timer-wakes", "12", "--notifications", "1", "--lock-cycles", "2",
                "--alkaline-self-discharge-pct-per-month", "0.25", "--nimh-self-discharge-pct-per-month", "1.25",
                "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
                "--combined-spread", "--usage-patterns")
        baseline = run_cli(*args)
        comparison = run_cli(*args, "--profile-compare")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(comparison.returncode, 0, comparison.stderr)
        report, combined = comparison.stdout.split("\nBattery profile comparison", 1)
        table, crossover = combined.split("\n\nProfile crossover summary", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertNotIn("NiMH AA x5", report)
        self.assertIn("estimates only, based on placeholder event costs", table)
        self.assertIn("Low / Replace (days)", table)
        rows = [line.strip() for line in table.splitlines() if " | " in line]
        self.assertEqual(rows, [
            "Scenario | Temperature | Alkaline AA x4 | NiMH AA x5",
            "Custom scenario | Nominal (20–25 °C) | 90 / 124 | 82 / 113",
            "Custom scenario | Winter (0 °C) | 90 / 124 | 74 / 101",
            "Custom scenario | Summer (40 °C) | 90 / 124 | 80 / 109",
        ])
        self.assertIn("0–100 light presses/day (step 1) with timer 12/day, notify 1/day on Low/Replace, lock 2/day",
                      crossover)
        crossover_rows = [line.strip() for line in crossover.splitlines() if " | " in line]
        self.assertEqual(crossover_rows, [
            "Temperature | Alkaline AA x4 longer (presses/day) | NiMH AA x5 longer (presses/day) | "
            "Equal (presses/day) | Crossover (presses/day)",
            "Nominal (20–25 °C) | 0–100 | none | none | none",
            "Winter (0 °C) | 0–100 | none | none | none",
            "Summer (40 °C) | 0–100 | none | none | none",
        ])

    def test_cli_profile_compare_reports_every_scenario_and_unbounded_days(self):
        comparison = run_cli("--profile-compare")
        self.assertEqual(comparison.returncode, 0, comparison.stderr)
        _, combined = comparison.stdout.split("\nBattery profile comparison", 1)
        table, crossover = combined.split("\n\nProfile crossover summary", 1)
        rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line][1:]
        self.assertEqual([row[0] for row in rows],
                         [scenario.name for scenario in bl.default_scenarios(self.constants) for _ in range(3)])
        self.assertEqual(rows[0][2:], ["1001 / 1417", "951 / 1346"])
        self.assertIn("0–100 light presses/day (step 1) with timer 4/day, notify 0/day on Low/Replace, lock 0/day",
                      crossover)
        self.assertEqual(crossover.count(" | 0–100 | none | none | none"), 3)

        unbounded = run_cli("--profile-compare", "--timer-wakes", "0")
        self.assertEqual(unbounded.returncode, 0, unbounded.stderr)
        _, combined_unbounded = unbounded.stdout.split("\nBattery profile comparison", 1)
        table, crossover = combined_unbounded.split("\n\nProfile crossover summary", 1)
        self.assertEqual(table.count(" | unbounded / unbounded | unbounded / unbounded"), 3)
        self.assertEqual(crossover.count(" | 1–100 | none | 0 | none"), 3)

    def test_profile_crossover_helpers_and_edge_cases(self):
        self.assertEqual(bl._longer_replace_profile(None, None), "equal")
        self.assertEqual(bl._longer_replace_profile(None, 10), "alkaline")
        self.assertEqual(bl._longer_replace_profile(10, None), "nimh")
        self.assertEqual(bl._longer_replace_profile(10, 10), "equal")
        self.assertEqual(bl._longer_replace_profile(11, 10), "alkaline")
        self.assertEqual(bl._longer_replace_profile(10, 11), "nimh")
        self.assertEqual(bl._format_int_ranges([]), "none")
        self.assertEqual(bl._format_int_ranges([0]), "0")
        self.assertEqual(bl._format_int_ranges([0, 1, 2]), "0–2")
        self.assertEqual(bl._format_int_ranges([0, 2, 3, 5, 6, 7]), "0, 2–3, 5–7")

    def test_cli_profile_compare_crossover_reports_crossover_and_no_recommendation(self):
        args = (
            "--profile", "nimh", "--light-presses", "4", "--sleep-ma", "0.2",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        baseline = run_cli(*args)
        comparison = run_cli(*args, "--profile-compare")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(comparison.returncode, 0, comparison.stderr)
        report, combined = comparison.stdout.split("\nBattery profile comparison", 1)
        self.assertEqual(report, baseline.stdout)
        _, crossover = combined.split("\n\nProfile crossover summary", 1)
        rows = [line.strip() for line in crossover.splitlines() if " | " in line]
        self.assertEqual(rows, [
            "Temperature | Alkaline AA x4 longer (presses/day) | NiMH AA x5 longer (presses/day) | "
            "Equal (presses/day) | Crossover (presses/day)",
            "Nominal (20–25 °C) | 0–100 | none | none | none",
            "Winter (0 °C) | 0–5 | 10–100 | 6–9 | 10 (equal at 6–9)",
            "Summer (40 °C) | 0–100 | none | none | none",
        ])
        lower = crossover.lower()
        for word in ("recommend", "prefer", "choose", "better", "best", "should"):
            self.assertNotIn(word, lower)

        # Verify boundary press counts directly against simulate_lifecycle.
        alk = replace(self.constants.alkaline, self_discharge_pct_per_month=Decimal("0.25"))
        nimh = replace(self.constants.nimh, self_discharge_pct_per_month=Decimal("1.25"))
        for presses, expected_cmp in ((5, "alkaline"), (6, "equal"), (9, "equal"), (10, "nimh")):
            sc = bl.Scenario("s", Decimal(presses), self.constants.default_timer_wakes_per_day,
                             Decimal(0), sleep_ma=Decimal("0.2"))
            ra = bl.simulate_lifecycle(alk, sc, self.constants, temperature_derating_pct=Decimal(20)).days_to_replace
            rn = bl.simulate_lifecycle(nimh, sc, self.constants, temperature_derating_pct=Decimal(10)).days_to_replace
            self.assertEqual(bl._longer_replace_profile(ra, rn), expected_cmp, (presses, ra, rn))

    def test_cli_profile_compare_crossover_covers_sharp_reversed_all_equal_and_parsed_costs(self):
        # Sharp crossover with no equal press count between leaders.
        sharp = run_cli(
            "--profile-compare", "--light-presses", "0", "--sleep-ma", "0.2",
            "--nimh-self-discharge-pct-per-month", "5",
            "--derating-alkaline-pct-at-0c", "40", "--derating-nimh-pct-at-0c", "10",
        )
        self.assertEqual(sharp.returncode, 0, sharp.stderr)
        self.assertIn("Winter (0 °C) | 0–3 | 4–100 | none | 4", sharp.stdout)

        # Reversed crossover (NiMH longer at lower press counts, Alkaline longer at higher press counts).
        reversed_x = run_cli(
            "--profile-compare", "--light-presses", "0", "--sleep-ma", "0.2",
            "--alkaline-self-discharge-pct-per-month", "2",
            "--nimh-self-discharge-pct-per-month", "0.5",
        )
        self.assertEqual(reversed_x.returncode, 0, reversed_x.stderr)
        _, crossover = reversed_x.stdout.split("\n\nProfile crossover summary", 1)
        self.assertIn("Nominal (20–25 °C) | 36, 39, 42–54, 56–100 | 0–24, 26–30 | "
                      "25, 31–35, 37–38, 40–41, 55 | 36 (equal at 31–35)", crossover)

        # Equal effective capacity across the entire swept range (no crossover).
        all_equal = run_cli("--profile-compare", "--sleep-ma", "0.2", "--derating-alkaline-pct-at-0c", "5")
        self.assertEqual(all_equal.returncode, 0, all_equal.stderr)
        self.assertIn("Winter (0 °C) | none | none | 0–100 | none", all_equal.stdout)

        # NiMH longer across the entire swept range (no crossover).
        nimh_all = run_cli(
            "--profile-compare", "--sleep-ma", "0.2",
            "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10",
        )
        self.assertEqual(nimh_all.returncode, 0, nimh_all.stderr)
        self.assertIn("Winter (0 °C) | none | 0–100 | none | none", nimh_all.stdout)

        # One profile unbounded at 0 presses (alkaline) crossing over to NiMH at higher presses.
        one_unbounded = run_cli(
            "--profile-compare", "--timer-wakes", "0",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10",
        )
        self.assertEqual(one_unbounded.returncode, 0, one_unbounded.stderr)
        self.assertIn("Winter (0 °C) | 0–26 | 31, 35–100 | 27–30, 32–34 | 31 (equal at 27–30)",
                      one_unbounded.stdout)

        # Crossover recomputes from parsed firmware MAH_PER_LIGHT_PUSH (doubling halves the crossover).
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, replacements = re.subn(r"(MAH_PER_LIGHT_PUSH\s*=\s*)[\d.]+f", r"\g<1>0.8f", ino)
            self.assertEqual(replacements, 1)
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            parsed = run_cli(
                "--root", tmp, "--profile-compare", "--light-presses", "4", "--sleep-ma", "0.2",
                "--alkaline-self-discharge-pct-per-month", "0.25",
                "--nimh-self-discharge-pct-per-month", "1.25",
                "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10",
            )
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        self.assertIn("Winter (0 °C) | 0–2 | 5–100 | 3–4 | 5 (equal at 3–4)", parsed.stdout)

    def test_cli_profile_compare_sleep_default_and_without_flag_reproduce_existing_outputs(self):
        # Matching only the report's sleep current reproduces the default comparison output byte-identically.
        for base_args, same_sleep in (
            (("--profile-compare",), ("0", "0.0")),
            (("--profile-compare", "--light-presses", "4", "--divider-drain"), ("0",)),
            (("--profile-compare", "--sleep-ma", "0.2", "--light-presses", "4",
              "--alkaline-self-discharge-pct-per-month", "0.25",
              "--nimh-self-discharge-pct-per-month", "1.25",
              "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10"), ("0.2", "0.20")),
        ):
            with self.subTest(base_args=base_args, same_sleep=same_sleep):
                baseline = run_cli(*base_args)
                self.assertEqual(baseline.returncode, 0, baseline.stderr)
                for value in same_sleep:
                    repeated = run_cli(*base_args, "--compare-sleep-ma", value)
                    self.assertEqual(repeated.returncode, 0, repeated.stderr)
                    self.assertEqual(repeated.stdout, baseline.stdout)

        # Direct helper calls with empty or baseline-only compare_sleep_ma match the default call.
        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(0), Decimal(0)), "nimh": (Decimal(0), Decimal(0))}
        default_text = bl._format_profile_comparison(scenarios, self.constants, profiles, derating)
        self.assertEqual(
            bl._format_profile_comparison(scenarios, self.constants, profiles, derating, compare_sleep_ma=()),
            default_text,
        )
        self.assertEqual(
            bl._format_profile_comparison(
                scenarios, self.constants, profiles, derating, compare_sleep_ma=(Decimal("0"), Decimal("0.0")),
            ),
            default_text,
        )

        # Without --profile-compare, --compare-sleep-ma leaves all other outputs byte-identical.
        for base_args in (
            (),
            ("--sleep-ma", "0.2", "--profile", "nimh", "--weekly-rhythm"),
            ("--year-profile", "--away-month", "8", "--usage-patterns"),
        ):
            with self.subTest(without_compare=base_args):
                baseline = run_cli(*base_args)
                with_sleep = run_cli(*base_args, "--compare-sleep-ma", "0.5")
                self.assertEqual(baseline.returncode, 0, baseline.stderr)
                self.assertEqual(with_sleep.returncode, 0, with_sleep.stderr)
                self.assertEqual(with_sleep.stdout, baseline.stdout)

    def test_cli_profile_compare_sleep_compares_stated_currents_and_cross_checks_sleep_ma(self):
        base_args = (
            "--profile", "alkaline", "--light-presses", "4",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        main_only = run_cli(*base_args)
        comparison = run_cli(
            *base_args, "--profile-compare",
            "--compare-sleep-ma", "0.5", "--compare-sleep-ma", "0.2", "--compare-sleep-ma", "0.5",
        )
        self.assertEqual(main_only.returncode, 0, main_only.stderr)
        self.assertEqual(comparison.returncode, 0, comparison.stderr)
        report, combined = comparison.stdout.split("\nBattery profile comparison", 1)
        table, crossover = combined.split("\n\nProfile crossover summary", 1)
        self.assertEqual(report, main_only.stdout)
        self.assertNotIn("NiMH AA x5", report)
        self.assertIn("Sleep currents compared: 0 mA (baseline), 0.2 mA, 0.5 mA.", table)

        rows = [line.strip() for line in table.splitlines() if " | " in line]
        self.assertEqual(rows, [
            "Scenario | Sleep input (mA) | Sleep drain (mAh/day) | Temperature | Alkaline AA x4 | NiMH AA x5",
            "Custom scenario | 0 | 0 | Nominal (20–25 °C) | 405 / 574 | 318 / 450",
            "Custom scenario | 0 | 0 | Winter (0 °C) | 324 / 459 | 286 / 405",
            "Custom scenario | 0 | 0 | Summer (40 °C) | 385 / 545 | 308 / 437",
            "Custom scenario | 0.2 | 4.8 | Nominal (20–25 °C) | 155 / 219 | 136 / 193",
            "Custom scenario | 0.2 | 4.8 | Winter (0 °C) | 124 / 176 | 123 / 174",
            "Custom scenario | 0.2 | 4.8 | Summer (40 °C) | 147 / 208 | 132 / 187",
            "Custom scenario | 0.5 | 12 | Nominal (20–25 °C) | 81 / 114 | 74 / 104",
            "Custom scenario | 0.5 | 12 | Winter (0 °C) | 65 / 91 | 66 / 94",
            "Custom scenario | 0.5 | 12 | Summer (40 °C) | 77 / 108 | 71 / 101",
        ])

        crossover_rows = [line.strip() for line in crossover.splitlines() if " | " in line]
        self.assertEqual(crossover_rows, [
            "Sleep input (mA) | Temperature | Alkaline AA x4 longer (presses/day) | "
            "NiMH AA x5 longer (presses/day) | Equal (presses/day) | Crossover (presses/day)",
            "0 | Nominal (20–25 °C) | 0–100 | none | none | none",
            "0 | Winter (0 °C) | 0–17 | 22–100 | 18–21 | 22 (equal at 18–21)",
            "0 | Summer (40 °C) | 0–100 | none | none | none",
            "0.2 | Nominal (20–25 °C) | 0–100 | none | none | none",
            "0.2 | Winter (0 °C) | 0–5 | 10–100 | 6–9 | 10 (equal at 6–9)",
            "0.2 | Summer (40 °C) | 0–100 | none | none | none",
            "0.5 | Nominal (20–25 °C) | 0–100 | none | none | none",
            "0.5 | Winter (0 °C) | none | 0–100 | none | none",
            "0.5 | Summer (40 °C) | 0–100 | none | none | none",
        ])

        # Cross-check every compared sleep current against standalone --sleep-ma --profile-compare
        # and nominal U4 sleep-current sensitivity rows.
        for index, current in enumerate(("0", "0.2", "0.5")):
            standalone = run_cli(*base_args, "--sleep-ma", current, "--profile-compare")
            self.assertEqual(standalone.returncode, 0, standalone.stderr)
            _, st_combined = standalone.stdout.split("\nBattery profile comparison", 1)
            st_table, st_cross = st_combined.split("\n\nProfile crossover summary", 1)
            st_table_rows = [line.strip().split(" | ") for line in st_table.splitlines() if " | " in line][1:]
            st_cross_rows = [line.strip().split(" | ") for line in st_cross.splitlines() if " | " in line][1:]
            slice_table = [r.split(" | ") for r in rows[1 + 3 * index:1 + 3 * (index + 1)]]
            slice_cross = [r.split(" | ") for r in crossover_rows[1 + 3 * index:1 + 3 * (index + 1)]]
            for got, expected in zip(slice_table, st_table_rows):
                self.assertEqual([got[0], got[3], got[4], got[5]], expected)
            for got, expected in zip(slice_cross, st_cross_rows):
                self.assertEqual(got[1:], expected)

        # Nominal rows match the main report's U4 sleep-current sensitivity table for alkaline.
        self.assertIn("    0.2 | 4.8 | 155 / 219", report)
        self.assertIn("    0.5 | 12 | 81 / 114", report)

        lower = combined.lower()
        for word in ("recommend", "prefer", "choose", "better", "best", "should"):
            self.assertNotIn(word, lower)

    def test_cli_profile_compare_sleep_handles_divider_drain_unbounded_all_scenarios_and_parsed_costs(self):
        # Separate divider drain uses the board-sleep header and reconciles standing drain with #217.
        div_args = ("--light-presses", "4", "--sleep-ma", "0.2", "--divider-drain")
        div_cmp = run_cli(*div_args, "--profile-compare", "--compare-sleep-ma", "0.5")
        self.assertEqual(div_cmp.returncode, 0, div_cmp.stderr)
        _, div_combined = div_cmp.stdout.split("\nBattery profile comparison", 1)
        div_table, div_cross = div_combined.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Sleep currents compared (board sleep inputs; separate divider drain included): "
            "0.2 mA (baseline), 0.5 mA.",
            div_table,
        )
        self.assertIn(
            "Scenario | Board sleep input (mA) | Total standing drain incl. divider (mAh/day) | "
            "Temperature | Alkaline AA x4 | NiMH AA x5",
            div_table,
        )
        self.assertIn("Custom scenario | 0.2 | 5.454545 | Nominal (20–25 °C) | 146 / 206 | 139 / 196", div_table)
        self.assertIn("Custom scenario | 0.5 | 12.654545 | Nominal (20–25 °C) | 78 / 111 | 74 / 105", div_table)
        self.assertIn("Board sleep input (mA) | Temperature | Alkaline AA x4 longer (presses/day)", div_cross)

        # Stated sleep current below baseline (0 mA with 0 timer wakes -> unbounded vs finite baseline).
        unbounded = run_cli(
            "--timer-wakes", "0", "--sleep-ma", "0.2", "--profile-compare", "--compare-sleep-ma", "0",
        )
        self.assertEqual(unbounded.returncode, 0, unbounded.stderr)
        _, ub_combined = unbounded.stdout.split("\nBattery profile comparison", 1)
        ub_table, ub_cross = ub_combined.split("\n\nProfile crossover summary", 1)
        self.assertIn("Sleep currents compared: 0 mA, 0.2 mA (baseline).", ub_table)
        self.assertIn(
            "Custom scenario | 0 | 0 | Nominal (20–25 °C) | unbounded / unbounded | unbounded / unbounded",
            ub_table,
        )
        self.assertIn("Custom scenario | 0.2 | 4.8 | Nominal (20–25 °C) | 251 / 355 | 238 / 337", ub_table)
        self.assertIn("0 | Nominal (20–25 °C) | 1–100 | none | 0 | none", ub_cross)
        self.assertIn("0.2 | Nominal (20–25 °C) | 0–100 | none | none | none", ub_cross)

        # All 10 default scenarios expand cleanly across baseline + stated sleep currents.
        all_scenarios = run_cli("--profile-compare", "--compare-sleep-ma", "0.5")
        self.assertEqual(all_scenarios.returncode, 0, all_scenarios.stderr)
        _, all_combined = all_scenarios.stdout.split("\nBattery profile comparison", 1)
        all_table, _ = all_combined.split("\n\nProfile crossover summary", 1)
        all_rows = [line.strip().split(" | ") for line in all_table.splitlines() if " | " in line][1:]
        self.assertEqual(len(all_rows), len(bl.default_scenarios(self.constants)) * 2 * 3)

        # Recomputes from parsed firmware constants.
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, replacements = re.subn(r"(MAH_PER_LIGHT_PUSH\s*=\s*)[\d.]+f", r"\g<1>0.8f", ino)
            self.assertEqual(replacements, 1)
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            parsed = run_cli(
                "--root", tmp, "--profile-compare", "--light-presses", "4",
                "--alkaline-self-discharge-pct-per-month", "0.25",
                "--nimh-self-discharge-pct-per-month", "1.25",
                "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10",
                "--compare-sleep-ma", "0.2",
            )
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        self.assertIn("0.2 | Winter (0 °C) | 0–2 | 5–100 | 3–4 | 5 (equal at 3–4)", parsed.stdout)

    def test_cli_profile_compare_sleep_rejects_invalid_values(self):
        for bad in ("-1", "abc", "nan", "inf", "-inf", "1e12"):
            for flags in (("--profile-compare",), ()):
                with self.subTest(bad=bad, flags=flags):
                    out = run_cli(*flags, f"--compare-sleep-ma={bad}")
                    self.assertEqual(out.returncode, 2)
                    self.assertIn("INVALID: --compare-sleep-ma", out.stderr)
                    self.assertEqual(out.stdout, "")

        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(0), Decimal(0)), "nimh": (Decimal(0), Decimal(0))}
        for bad in (-1, Decimal("-0.1"), Decimal("NaN"), Decimal("Infinity"),
                    bl.MAX_CLI_VALUE + 1, True, "abc", None):
            with self.subTest(direct_bad=bad):
                with self.assertRaises(ValueError):
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating, compare_sleep_ma=(bad,),
                    )

    def test_cli_profile_compare_temperature_default_and_without_flag_reproduce_existing_outputs(self):
        # Selecting all three temperature regimes reproduces the default comparison output byte-identically,
        # both standalone and combined with --compare-sleep-ma and --divider-drain.
        all_three = (
            "--compare-temperature", "summer",
            "--compare-temperature", "nominal",
            "--compare-temperature", "winter",
            "--compare-temperature", "winter",
        )
        for base_args in (
            ("--profile-compare",),
            ("--profile-compare", "--light-presses", "4", "--divider-drain"),
            ("--profile-compare", "--sleep-ma", "0.2", "--light-presses", "4",
             "--alkaline-self-discharge-pct-per-month", "0.25",
             "--nimh-self-discharge-pct-per-month", "1.25",
             "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
             "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3"),
            ("--profile-compare", "--light-presses", "4",
             "--compare-sleep-ma", "0.2", "--compare-sleep-ma", "0.5",
             "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10"),
        ):
            with self.subTest(base_args=base_args):
                baseline = run_cli(*base_args)
                repeated = run_cli(*base_args, *all_three)
                self.assertEqual(baseline.returncode, 0, baseline.stderr)
                self.assertEqual(repeated.returncode, 0, repeated.stderr)
                self.assertEqual(repeated.stdout, baseline.stdout)

        # Direct helper calls with empty or all-three compare_temperatures match the default call.
        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(20), Decimal(5)), "nimh": (Decimal(10), Decimal(3))}
        default_text = bl._format_profile_comparison(scenarios, self.constants, profiles, derating)
        self.assertEqual(
            bl._format_profile_comparison(scenarios, self.constants, profiles, derating, compare_temperatures=()),
            default_text,
        )
        self.assertEqual(
            bl._format_profile_comparison(
                scenarios, self.constants, profiles, derating,
                compare_temperatures=("summer", "nominal", "winter", "nominal"),
            ),
            default_text,
        )

        # Without --profile-compare, --compare-temperature leaves all other outputs byte-identical.
        for base_args in (
            (),
            ("--sleep-ma", "0.2", "--profile", "nimh", "--weekly-rhythm"),
            ("--year-profile", "--away-month", "8", "--usage-patterns"),
        ):
            with self.subTest(without_compare=base_args):
                baseline = run_cli(*base_args)
                with_temp = run_cli(*base_args, "--compare-temperature", "winter")
                self.assertEqual(baseline.returncode, 0, baseline.stderr)
                self.assertEqual(with_temp.returncode, 0, with_temp.stderr)
                self.assertEqual(with_temp.stdout, baseline.stdout)

    def test_cli_profile_compare_temperature_filters_stated_temperatures_and_cross_checks_default(self):
        base_args = (
            "--profile", "alkaline", "--light-presses", "4", "--sleep-ma", "0.2",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        main_only = run_cli(*base_args)
        full_cmp = run_cli(*base_args, "--profile-compare")
        self.assertEqual(main_only.returncode, 0, main_only.stderr)
        self.assertEqual(full_cmp.returncode, 0, full_cmp.stderr)
        _, full_combined = full_cmp.stdout.split("\nBattery profile comparison", 1)
        full_table, full_cross = full_combined.split("\n\nProfile crossover summary", 1)
        full_table_rows = [line.strip() for line in full_table.splitlines() if " | " in line]
        full_cross_rows = [line.strip() for line in full_cross.splitlines() if " | " in line]

        for temp_key, temp_idx, temp_label, derating_line in (
            ("nominal", 1, "Nominal (20–25 °C)",
             "Applied temperature derating: Alkaline AA x4 0% at 20–25 °C; NiMH AA x5 0% at 20–25 °C."),
            ("winter", 2, "Winter (0 °C)",
             "Applied temperature derating: Alkaline AA x4 20% at 0 °C; NiMH AA x5 10% at 0 °C."),
            ("summer", 3, "Summer (40 °C)",
             "Applied temperature derating: Alkaline AA x4 5% at 40 °C; NiMH AA x5 3% at 40 °C."),
        ):
            with self.subTest(temp_key=temp_key):
                single = run_cli(*base_args, "--profile-compare", "--compare-temperature", temp_key)
                self.assertEqual(single.returncode, 0, single.stderr)
                report, combined = single.stdout.split("\nBattery profile comparison", 1)
                table, crossover = combined.split("\n\nProfile crossover summary", 1)
                self.assertEqual(report, main_only.stdout)
                self.assertNotIn("NiMH AA x5", report)
                self.assertIn(f"Temperature compared: {temp_label}.", table)
                self.assertIn(derating_line, table)
                self.assertIn("temperature derating inputs at the compared temperature.", crossover)
                self.assertEqual(
                    [line.strip() for line in table.splitlines() if " | " in line],
                    [full_table_rows[0], full_table_rows[temp_idx]],
                )
                self.assertEqual(
                    [line.strip() for line in crossover.splitlines() if " | " in line],
                    [full_cross_rows[0], full_cross_rows[temp_idx]],
                )
                lower = combined.lower()
                for word in ("recommend", "prefer", "choose", "better", "best", "should"):
                    self.assertNotIn(word, lower)

        # Multiple stated temperatures are deduplicated and shown in canonical order.
        two_temps = run_cli(
            *base_args, "--profile-compare",
            "--compare-temperature", "summer",
            "--compare-temperature", "winter",
            "--compare-temperature", "summer",
        )
        self.assertEqual(two_temps.returncode, 0, two_temps.stderr)
        _, two_combined = two_temps.stdout.split("\nBattery profile comparison", 1)
        two_table, two_cross = two_combined.split("\n\nProfile crossover summary", 1)
        self.assertIn("Temperatures compared: Winter (0 °C), Summer (40 °C).", two_table)
        self.assertIn(
            "Applied temperature derating: Alkaline AA x4 20% at 0 °C, 5% at 40 °C; "
            "NiMH AA x5 10% at 0 °C, 3% at 40 °C.",
            two_table,
        )
        self.assertIn("temperature derating inputs at the compared temperatures.", two_cross)
        self.assertEqual(
            [line.strip() for line in two_table.splitlines() if " | " in line],
            [full_table_rows[0], full_table_rows[2], full_table_rows[3]],
        )
        self.assertEqual(
            [line.strip() for line in two_cross.splitlines() if " | " in line],
            [full_cross_rows[0], full_cross_rows[2], full_cross_rows[3]],
        )

        # Default 0% derating is still shown transparently when no --derating-* flag is supplied.
        zero_derating = run_cli("--light-presses", "4", "--profile-compare", "--compare-temperature", "winter")
        self.assertEqual(zero_derating.returncode, 0, zero_derating.stderr)
        self.assertIn(
            "Applied temperature derating: Alkaline AA x4 0% at 0 °C; NiMH AA x5 0% at 0 °C.",
            zero_derating.stdout,
        )

    def test_cli_profile_compare_temperature_combines_with_sleep_divider_unbounded_all_scenarios_and_parsed_costs(self):
        # Combines --compare-temperature with --compare-sleep-ma (exact docs/POWER_BUDGET.md example).
        base_args = (
            "--light-presses", "4",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        full_sleep = run_cli(
            *base_args, "--profile-compare", "--compare-sleep-ma", "0.2", "--compare-sleep-ma", "0.5",
        )
        winter_sleep = run_cli(
            *base_args, "--profile-compare", "--compare-sleep-ma", "0.2", "--compare-sleep-ma", "0.5",
            "--compare-temperature", "winter",
        )
        self.assertEqual(full_sleep.returncode, 0, full_sleep.stderr)
        self.assertEqual(winter_sleep.returncode, 0, winter_sleep.stderr)
        _, ws_combined = winter_sleep.stdout.split("\nBattery profile comparison", 1)
        ws_table, ws_cross = ws_combined.split("\n\nProfile crossover summary", 1)
        self.assertIn("Sleep currents compared: 0 mA (baseline), 0.2 mA, 0.5 mA.", ws_table)
        self.assertIn("Temperature compared: Winter (0 °C).", ws_table)
        self.assertIn(
            "Applied temperature derating: Alkaline AA x4 20% at 0 °C; NiMH AA x5 10% at 0 °C.",
            ws_table,
        )
        self.assertIn(
            "and the compared sleep currents plus the report's divider, self-discharge and "
            "temperature derating inputs at the compared temperature.",
            ws_cross,
        )
        ws_table_rows = [line.strip() for line in ws_table.splitlines() if " | " in line]
        self.assertEqual(ws_table_rows, [
            "Scenario | Sleep input (mA) | Sleep drain (mAh/day) | Temperature | Alkaline AA x4 | NiMH AA x5",
            "Custom scenario | 0 | 0 | Winter (0 °C) | 324 / 459 | 286 / 405",
            "Custom scenario | 0.2 | 4.8 | Winter (0 °C) | 124 / 176 | 123 / 174",
            "Custom scenario | 0.5 | 12 | Winter (0 °C) | 65 / 91 | 66 / 94",
        ])
        ws_cross_rows = [line.strip() for line in ws_cross.splitlines() if " | " in line]
        self.assertEqual(ws_cross_rows, [
            "Sleep input (mA) | Temperature | Alkaline AA x4 longer (presses/day) | "
            "NiMH AA x5 longer (presses/day) | Equal (presses/day) | Crossover (presses/day)",
            "0 | Winter (0 °C) | 0–17 | 22–100 | 18–21 | 22 (equal at 18–21)",
            "0.2 | Winter (0 °C) | 0–5 | 10–100 | 6–9 | 10 (equal at 6–9)",
            "0.5 | Winter (0 °C) | none | 0–100 | none | none",
        ])

        # Every row matches the Winter (0 °C) slice of the unfiltered sleep comparison.
        _, fs_combined = full_sleep.stdout.split("\nBattery profile comparison", 1)
        fs_table, fs_cross = fs_combined.split("\n\nProfile crossover summary", 1)
        fs_table_rows = [line.strip() for line in fs_table.splitlines() if " | " in line]
        fs_cross_rows = [line.strip() for line in fs_cross.splitlines() if " | " in line]
        self.assertEqual(
            ws_table_rows[1:],
            [row for row in fs_table_rows[1:] if " | Winter (0 °C) | " in row],
        )
        self.assertEqual(
            ws_cross_rows[1:],
            [row for row in fs_cross_rows[1:] if " | Winter (0 °C) | " in row],
        )

        # Separate divider drain + --compare-sleep-ma + --compare-temperature.
        div_cmp = run_cli(
            "--light-presses", "4", "--sleep-ma", "0.2", "--divider-drain",
            "--derating-alkaline-pct-at-40c", "5", "--derating-nimh-pct-at-40c", "3",
            "--profile-compare", "--compare-sleep-ma", "0.5", "--compare-temperature", "summer",
        )
        self.assertEqual(div_cmp.returncode, 0, div_cmp.stderr)
        _, div_combined = div_cmp.stdout.split("\nBattery profile comparison", 1)
        div_table, div_cross = div_combined.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Sleep currents compared (board sleep inputs; separate divider drain included): "
            "0.2 mA (baseline), 0.5 mA.",
            div_table,
        )
        self.assertIn("Temperature compared: Summer (40 °C).", div_table)
        self.assertIn(
            "Applied temperature derating: Alkaline AA x4 5% at 40 °C; NiMH AA x5 3% at 40 °C.",
            div_table,
        )
        div_rows = [line.strip() for line in div_table.splitlines() if " | " in line][1:]
        self.assertEqual(len(div_rows), 2)
        self.assertTrue(all(" | Summer (40 °C) | " in row for row in div_rows))
        self.assertIn("Board sleep input (mA) | Temperature | Alkaline AA x4 longer (presses/day)", div_cross)

        # Unbounded days with zero timer wakes and 0 mA sleep at Winter (0 °C).
        unbounded = run_cli(
            "--timer-wakes", "0", "--sleep-ma", "0.2",
            "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10",
            "--profile-compare", "--compare-sleep-ma", "0", "--compare-temperature", "winter",
        )
        self.assertEqual(unbounded.returncode, 0, unbounded.stderr)
        _, ub_combined = unbounded.stdout.split("\nBattery profile comparison", 1)
        ub_table, ub_cross = ub_combined.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Custom scenario | 0 | 0 | Winter (0 °C) | unbounded / unbounded | unbounded / unbounded",
            ub_table,
        )
        self.assertIn("0 | Winter (0 °C) | none | 1–100 | 0 | none", ub_cross)

        # All 10 default scenarios expand cleanly for stated temperature (with and without extra sleep).
        default_count = len(bl.default_scenarios(self.constants))
        for extra_flags, expected_rows in (
            (("--compare-temperature", "winter"), default_count),
            (("--compare-temperature", "winter", "--compare-sleep-ma", "0.5"), default_count * 2),
        ):
            with self.subTest(extra_flags=extra_flags):
                out = run_cli("--profile-compare", *extra_flags)
                self.assertEqual(out.returncode, 0, out.stderr)
                _, comb = out.stdout.split("\nBattery profile comparison", 1)
                tbl, _ = comb.split("\n\nProfile crossover summary", 1)
                tbl_rows = [line.strip() for line in tbl.splitlines() if " | " in line][1:]
                self.assertEqual(len(tbl_rows), expected_rows)
                self.assertTrue(all(" | Winter (0 °C) | " in row for row in tbl_rows))

        # Recomputes from parsed firmware constants.
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, replacements = re.subn(r"(MAH_PER_LIGHT_PUSH\s*=\s*)[\d.]+f", r"\g<1>0.8f", ino)
            self.assertEqual(replacements, 1)
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            parsed = run_cli(
                "--root", tmp, "--profile-compare", "--light-presses", "4",
                "--alkaline-self-discharge-pct-per-month", "0.25",
                "--nimh-self-discharge-pct-per-month", "1.25",
                "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10",
                "--compare-sleep-ma", "0.2", "--compare-temperature", "winter",
            )
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        self.assertIn("0.2 | Winter (0 °C) | 0–2 | 5–100 | 3–4 | 5 (equal at 3–4)", parsed.stdout)

    def test_cli_profile_compare_temperature_rejects_invalid_values(self):
        for bad in ("0c", "40c", "cold", "hot", "all", "25", ""):
            for flags in (("--profile-compare",), ()):
                with self.subTest(bad=bad, flags=flags):
                    out = run_cli(*flags, f"--compare-temperature={bad}")
                    self.assertEqual(out.returncode, 2)
                    self.assertIn("error:", out.stderr)
                    self.assertIn("--compare-temperature", out.stderr)
                    self.assertEqual(out.stdout, "")

        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(0), Decimal(0)), "nimh": (Decimal(0), Decimal(0))}
        for bad in ("0c", "40c", "all", "cold", "", 0, 40, Decimal(0), True, None):
            with self.subTest(direct_bad=bad):
                with self.assertRaises(ValueError):
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating, compare_temperatures=(bad,),
                    )

    def test_cli_profile_compare_usage_pattern_default_and_without_flag_reproduce_existing_outputs(self):
        # Direct helper calls with empty compare_usage_patterns match default calls byte-identically.
        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(20), Decimal(5)), "nimh": (Decimal(10), Decimal(3))}
        for kwargs in (
            {},
            {"compare_sleep_ma": (Decimal("0.2"),)},
            {"compare_temperatures": ("winter",)},
            {"compare_sleep_ma": (Decimal("0.2"),), "compare_temperatures": ("winter",)},
        ):
            with self.subTest(kwargs=kwargs):
                default_text = bl._format_profile_comparison(
                    scenarios, self.constants, profiles, derating, **kwargs,
                )
                self.assertEqual(
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating,
                        compare_usage_patterns=(), **kwargs,
                    ),
                    default_text,
                )

        # Redundant baseline-only --compare-sleep-ma or all-three --compare-temperature flags
        # keep --compare-usage-pattern output byte-identical.
        usage_base = (
            "--sleep-ma", "0.2",
            "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10",
            "--profile-compare", "--compare-usage-pattern", "moderate",
        )
        baseline_usage = run_cli(*usage_base)
        self.assertEqual(baseline_usage.returncode, 0, baseline_usage.stderr)
        for extra in (
            ("--compare-sleep-ma", "0.2"),
            ("--compare-temperature", "summer", "--compare-temperature", "nominal",
             "--compare-temperature", "winter"),
        ):
            with self.subTest(redundant_extra=extra):
                repeated = run_cli(*usage_base, *extra)
                self.assertEqual(repeated.returncode, 0, repeated.stderr)
                self.assertEqual(repeated.stdout, baseline_usage.stdout)

        # Without --profile-compare, --compare-usage-pattern leaves all other outputs byte-identical.
        for base_args in (
            (),
            ("--light-presses", "4"),
            ("--sleep-ma", "0.2", "--profile", "nimh", "--weekly-rhythm"),
            ("--year-profile", "--away-month", "8", "--usage-patterns"),
        ):
            with self.subTest(without_compare=base_args):
                baseline = run_cli(*base_args)
                with_usage = run_cli(*base_args, "--compare-usage-pattern", "moderate")
                self.assertEqual(baseline.returncode, 0, baseline.stderr)
                self.assertEqual(with_usage.returncode, 0, with_usage.stderr)
                self.assertEqual(with_usage.stdout, baseline.stdout)

    def test_cli_profile_compare_usage_pattern_selects_builtin_patterns_and_cross_checks_inputs(self):
        base_args = (
            "--profile", "alkaline", "--sleep-ma", "0.2",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        main_only = run_cli(*base_args)
        full_cmp = run_cli(*base_args, "--profile-compare")
        usage_all_profiles = run_cli(
            "--sleep-ma", "0.2",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--usage-patterns",
        )
        self.assertEqual(main_only.returncode, 0, main_only.stderr)
        self.assertEqual(full_cmp.returncode, 0, full_cmp.stderr)
        self.assertEqual(usage_all_profiles.returncode, 0, usage_all_profiles.stderr)

        _, full_combined = full_cmp.stdout.split("\nBattery profile comparison", 1)
        full_table, full_cross = full_combined.split("\n\nProfile crossover summary", 1)
        full_table_rows = [line.strip() for line in full_table.splitlines() if " | " in line]
        full_cross_rows = [line.strip() for line in full_cross.splitlines() if " | " in line]

        _, usage_table = usage_all_profiles.stdout.split("\nUsage pattern sensitivity", 1)
        usage_rows_by_name = {
            parts[0]: parts[1:]
            for parts in (line.strip().split(" | ") for line in usage_table.splitlines() if " | " in line)
        }

        patterns = (
            ("idle", "Idle (timer only, notify off)"),
            ("light", "Light use (2 presses/day, notify off)"),
            ("moderate", "Moderate use (4 presses/day, notify off)"),
            ("heavy", "Heavy use (10 presses/day, notify off)"),
        )
        for key, label in patterns:
            with self.subTest(pattern=key):
                single = run_cli(*base_args, "--profile-compare", "--compare-usage-pattern", key)
                self.assertEqual(single.returncode, 0, single.stderr)
                report, combined = single.stdout.split("\nBattery profile comparison", 1)
                table, crossover = combined.split("\n\nProfile crossover summary", 1)
                self.assertEqual(report, main_only.stdout)
                self.assertNotIn("NiMH AA x5", report)
                self.assertIn(
                    "Uses the stated usage-pattern inputs (4 timer wakes/day from firmware, "
                    "zero notifications and zero lock cycles), the report's sleep and divider inputs, "
                    "and each profile's self-discharge and temperature derating assumptions.",
                    table,
                )
                self.assertIn(f"Usage pattern compared: {label}.", table)
                expected_rows = [full_table_rows[0], *(r for r in full_table_rows[1:] if r.startswith(f"{label} | "))]
                got_rows = [line.strip() for line in table.splitlines() if " | " in line]
                self.assertEqual(got_rows, expected_rows)
                self.assertEqual(len(got_rows), 4)
                # Nominal row matches #264 --usage-patterns identically for both profiles.
                nominal_parts = got_rows[1].split(" | ")
                self.assertEqual(nominal_parts[1], "Nominal (20–25 °C)")
                self.assertEqual(nominal_parts[2:], usage_rows_by_name[label])
                # Crossover rows match the default comparison identically.
                self.assertEqual(
                    [line.strip() for line in crossover.splitlines() if " | " in line],
                    full_cross_rows,
                )
                lower = combined.lower()
                for word in ("recommend", "prefer", "choose", "better", "best", "should"):
                    self.assertNotIn(word, lower)

        # Multiple patterns are deduplicated and shown in canonical order (idle, light, moderate, heavy).
        multi = run_cli(
            *base_args, "--profile-compare",
            "--compare-usage-pattern", "heavy",
            "--compare-usage-pattern", "light",
            "--compare-usage-pattern", "heavy",
        )
        self.assertEqual(multi.returncode, 0, multi.stderr)
        _, multi_combined = multi.stdout.split("\nBattery profile comparison", 1)
        multi_table, _ = multi_combined.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Usage patterns compared: Light use (2 presses/day, notify off), "
            "Heavy use (10 presses/day, notify off).",
            multi_table,
        )
        expected_multi = [
            full_table_rows[0],
            *(r for r in full_table_rows[1:]
              if r.startswith("Light use (2 presses/day, notify off) | ")
              or r.startswith("Heavy use (10 presses/day, notify off) | ")),
        ]
        self.assertEqual(
            [line.strip() for line in multi_table.splitlines() if " | " in line],
            expected_multi,
        )

        # Selecting all four built-in usage patterns compares those 4 patterns (not all 10 default scenarios).
        all_four = run_cli(
            *base_args, "--profile-compare",
            "--compare-usage-pattern", "heavy", "--compare-usage-pattern", "idle",
            "--compare-usage-pattern", "moderate", "--compare-usage-pattern", "light",
        )
        self.assertEqual(all_four.returncode, 0, all_four.stderr)
        _, all4_combined = all_four.stdout.split("\nBattery profile comparison", 1)
        all4_table, _ = all4_combined.split("\n\nProfile crossover summary", 1)
        all4_rows = [line.strip() for line in all4_table.splitlines() if " | " in line][1:]
        self.assertEqual(len(all4_rows), 4 * 3)
        self.assertEqual(
            [row.split(" | ")[0] for row in all4_rows[::3]],
            [label for _, label in patterns],
        )

        # Custom main-report event flags do not alter --compare-usage-pattern (reuses #264 inputs),
        # while the custom main report stays unchanged.
        custom_args = (
            *base_args, "--timer-wakes", "0", "--light-presses", "100",
            "--notifications", "4", "--lock-cycles", "2",
        )
        custom_main = run_cli(*custom_args)
        custom_usage_cmp = run_cli(*custom_args, "--profile-compare", "--compare-usage-pattern", "moderate")
        plain_usage_cmp = run_cli(*base_args, "--profile-compare", "--compare-usage-pattern", "moderate")
        self.assertEqual(custom_main.returncode, 0, custom_main.stderr)
        self.assertEqual(custom_usage_cmp.returncode, 0, custom_usage_cmp.stderr)
        self.assertEqual(plain_usage_cmp.returncode, 0, plain_usage_cmp.stderr)
        custom_report, custom_section = custom_usage_cmp.stdout.split("\nBattery profile comparison", 1)
        _, plain_section = plain_usage_cmp.stdout.split("\nBattery profile comparison", 1)
        self.assertEqual(custom_report, custom_main.stdout)
        self.assertEqual(custom_section, plain_section)

    def test_cli_profile_compare_usage_pattern_combines_with_sleep_temperature_divider_unbounded_and_parsed_costs(self):
        # Exact docs/POWER_BUDGET.md example: --compare-usage-pattern + --compare-sleep-ma + --compare-temperature.
        base_args = (
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        full_sleep_temp = run_cli(
            *base_args, "--profile-compare",
            "--compare-sleep-ma", "0.2", "--compare-sleep-ma", "0.5",
            "--compare-temperature", "winter",
        )
        combined_cmp = run_cli(
            *base_args, "--profile-compare",
            "--compare-usage-pattern", "moderate", "--compare-usage-pattern", "heavy",
            "--compare-sleep-ma", "0.2", "--compare-sleep-ma", "0.5",
            "--compare-temperature", "winter",
        )
        self.assertEqual(full_sleep_temp.returncode, 0, full_sleep_temp.stderr)
        self.assertEqual(combined_cmp.returncode, 0, combined_cmp.stderr)
        _, comb = combined_cmp.stdout.split("\nBattery profile comparison", 1)
        table, crossover = comb.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Usage patterns compared: Moderate use (4 presses/day, notify off), "
            "Heavy use (10 presses/day, notify off).",
            table,
        )
        self.assertIn("Sleep currents compared: 0 mA (baseline), 0.2 mA, 0.5 mA.", table)
        self.assertIn("Temperature compared: Winter (0 °C).", table)
        self.assertIn(
            "Applied temperature derating: Alkaline AA x4 20% at 0 °C; NiMH AA x5 10% at 0 °C.",
            table,
        )
        table_rows = [line.strip() for line in table.splitlines() if " | " in line]
        self.assertEqual(table_rows, [
            "Scenario | Sleep input (mA) | Sleep drain (mAh/day) | Temperature | Alkaline AA x4 | NiMH AA x5",
            "Moderate use (4 presses/day, notify off) | 0 | 0 | Winter (0 °C) | 324 / 459 | 286 / 405",
            "Moderate use (4 presses/day, notify off) | 0.2 | 4.8 | Winter (0 °C) | 124 / 176 | 123 / 174",
            "Moderate use (4 presses/day, notify off) | 0.5 | 12 | Winter (0 °C) | 65 / 91 | 66 / 94",
            "Heavy use (10 presses/day, notify off) | 0 | 0 | Winter (0 °C) | 179 / 254 | 172 / 243",
            "Heavy use (10 presses/day, notify off) | 0.2 | 4.8 | Winter (0 °C) | 95 / 134 | 96 / 135",
            "Heavy use (10 presses/day, notify off) | 0.5 | 12 | Winter (0 °C) | 56 / 79 | 58 / 81",
        ])
        cross_rows = [line.strip() for line in crossover.splitlines() if " | " in line]
        self.assertEqual(cross_rows, [
            "Sleep input (mA) | Temperature | Alkaline AA x4 longer (presses/day) | "
            "NiMH AA x5 longer (presses/day) | Equal (presses/day) | Crossover (presses/day)",
            "0 | Winter (0 °C) | 0–17 | 22–100 | 18–21 | 22 (equal at 18–21)",
            "0.2 | Winter (0 °C) | 0–5 | 10–100 | 6–9 | 10 (equal at 6–9)",
            "0.5 | Winter (0 °C) | none | 0–100 | none | none",
        ])

        # Every row matches the Moderate + Heavy slice of the unfiltered sleep+temperature comparison.
        _, full_comb = full_sleep_temp.stdout.split("\nBattery profile comparison", 1)
        full_tbl, full_cross = full_comb.split("\n\nProfile crossover summary", 1)
        full_tbl_rows = [line.strip() for line in full_tbl.splitlines() if " | " in line]
        full_cross_rows = [line.strip() for line in full_cross.splitlines() if " | " in line]
        self.assertEqual(
            table_rows[1:],
            [r for r in full_tbl_rows[1:]
             if r.startswith("Moderate use (4 presses/day, notify off) | ")
             or r.startswith("Heavy use (10 presses/day, notify off) | ")],
        )
        self.assertEqual(cross_rows, full_cross_rows)

        # Separate divider drain + --compare-usage-pattern + --compare-sleep-ma + --compare-temperature.
        div_cmp = run_cli(
            "--sleep-ma", "0.2", "--divider-drain",
            "--derating-alkaline-pct-at-40c", "5", "--derating-nimh-pct-at-40c", "3",
            "--profile-compare", "--compare-usage-pattern", "moderate",
            "--compare-sleep-ma", "0.5", "--compare-temperature", "summer",
        )
        self.assertEqual(div_cmp.returncode, 0, div_cmp.stderr)
        _, div_comb = div_cmp.stdout.split("\nBattery profile comparison", 1)
        div_tbl, div_cross = div_comb.split("\n\nProfile crossover summary", 1)
        self.assertIn("Usage pattern compared: Moderate use (4 presses/day, notify off).", div_tbl)
        self.assertIn(
            "Sleep currents compared (board sleep inputs; separate divider drain included): "
            "0.2 mA (baseline), 0.5 mA.",
            div_tbl,
        )
        self.assertIn("Temperature compared: Summer (40 °C).", div_tbl)
        div_rows = [line.strip() for line in div_tbl.splitlines() if " | " in line]
        self.assertEqual(div_rows[0], (
            "Scenario | Board sleep input (mA) | Total standing drain incl. divider (mAh/day) | "
            "Temperature | Alkaline AA x4 | NiMH AA x5"
        ))
        self.assertEqual(len(div_rows), 3)
        self.assertTrue(all(
            row.startswith("Moderate use (4 presses/day, notify off) | ") and " | Summer (40 °C) | " in row
            for row in div_rows[1:]
        ))
        self.assertIn("Board sleep input (mA) | Temperature | Alkaline AA x4 longer (presses/day)", div_cross)

        # Recomputes from parsed firmware constants (event cost + timer wake interval + zero-drain unbounded).
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, rep_push = re.subn(r"(MAH_PER_LIGHT_PUSH\s*=\s*)[\d.]+f", r"\g<1>0.8f", ino)
            changed_ino, rep_timer = re.subn(
                r"(TIMER_WAKEUP_US\s*=\s*)[^;]+;", r"\g<1>2ULL * 60ULL * 60ULL * 1000000ULL;", changed_ino,
            )
            self.assertEqual(rep_push, 1)
            self.assertEqual(rep_timer, 1)
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            parsed = run_cli(
                "--root", tmp, "--profile-compare",
                "--alkaline-self-discharge-pct-per-month", "0.25",
                "--nimh-self-discharge-pct-per-month", "1.25",
                "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10",
                "--compare-usage-pattern", "moderate",
                "--compare-sleep-ma", "0.2", "--compare-temperature", "winter",
            )
            zero_timer_ino, rep_zero = re.subn(r"(MAH_PER_TIMER_WAKE\s*=\s*)[\d.]+f", r"\g<1>0.0f", ino)
            self.assertEqual(rep_zero, 1)
            (fw / "door_lock.ino").write_text(zero_timer_ino, encoding="utf-8")
            unbounded = run_cli(
                "--root", tmp, "--sleep-ma", "0.2",
                "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10",
                "--profile-compare", "--compare-usage-pattern", "idle",
                "--compare-sleep-ma", "0", "--compare-temperature", "winter",
            )
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        self.assertIn("12 timer wakes/day from firmware", parsed.stdout)
        self.assertIn("timer 12/day, notify 0/day on Low/Replace, lock 0/day", parsed.stdout)
        c_mod = replace(
            self.constants,
            mah_per_light_push=Decimal("0.8"),
            default_timer_wakes_per_day=Decimal(12),
        )
        alk_mod = replace(c_mod.alkaline, self_discharge_pct_per_month=Decimal("0.25"))
        nimh_mod = replace(c_mod.nimh, self_discharge_pct_per_month=Decimal("1.25"))
        _, _, mod_scenario, _ = bl._usage_pattern_scenarios(c_mod, Decimal("0.2"), Decimal(0))
        alk_res = bl.simulate_lifecycle(alk_mod, mod_scenario, c_mod, temperature_derating_pct=Decimal(20))
        nimh_res = bl.simulate_lifecycle(nimh_mod, mod_scenario, c_mod, temperature_derating_pct=Decimal(10))
        self.assertIn(
            f"Moderate use (4 presses/day, notify off) | 0.2 | 4.8 | Winter (0 °C) | "
            f"{alk_res.days_to_low} / {alk_res.days_to_replace} | "
            f"{nimh_res.days_to_low} / {nimh_res.days_to_replace}",
            parsed.stdout,
        )

        self.assertEqual(unbounded.returncode, 0, unbounded.stderr)
        self.assertIn(
            "Idle (timer only, notify off) | 0 | 0 | Winter (0 °C) | "
            "unbounded / unbounded | unbounded / unbounded",
            unbounded.stdout,
        )

    def test_cli_profile_compare_usage_pattern_rejects_invalid_values(self):
        for bad in ("all", "medium", "custom", "Idle", "4", "weekend-heavy", ""):
            for flags in (("--profile-compare",), ()):
                with self.subTest(bad=bad, flags=flags):
                    out = run_cli(*flags, f"--compare-usage-pattern={bad}")
                    self.assertEqual(out.returncode, 2)
                    self.assertIn("error:", out.stderr)
                    self.assertIn("--compare-usage-pattern", out.stderr)
                    self.assertEqual(out.stdout, "")

        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(0), Decimal(0)), "nimh": (Decimal(0), Decimal(0))}
        for bad in ("all", "medium", "custom", "Idle", "", 0, 4, Decimal(4), True, None):
            with self.subTest(direct_bad=bad):
                with self.assertRaises(ValueError):
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating, compare_usage_patterns=(bad,),
                    )

    def test_cli_profile_compare_start_charge_preserves_sleep_abbreviation(self):
        args = (
            "--profile-compare", "--compare-sleep-ma", "0.5",
            "--compare-temperature", "winter", "--compare-usage-pattern", "moderate",
            "--compare-start-charge-pct", "90",
        )
        full = run_cli(*args, "--compare-sleep-ma", "0.2")
        abbreviated = run_cli(*args, "--compare-s=0.2")
        self.assertEqual(full.returncode, 0, full.stderr)
        self.assertEqual(abbreviated.returncode, 0, abbreviated.stderr)
        self.assertEqual(abbreviated.stdout, full.stdout)
        self.assertEqual(abbreviated.stderr, full.stderr)

    def test_cli_profile_compare_start_charge_default_and_without_flag_reproduce_existing_outputs(self):
        # Stating only 100% reproduces the default comparison output byte-identically across
        # standalone, combined compare flags, and existing --start-charge-pct.
        for base_args in (
            ("--profile-compare",),
            ("--profile-compare", "--light-presses", "4", "--divider-drain"),
            ("--profile-compare", "--sleep-ma", "0.2", "--light-presses", "4",
             "--alkaline-self-discharge-pct-per-month", "0.25",
             "--nimh-self-discharge-pct-per-month", "1.25",
             "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
             "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3"),
            ("--profile-compare", "--compare-usage-pattern", "moderate",
             "--compare-sleep-ma", "0.2", "--compare-temperature", "winter",
             "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10"),
            ("--profile-compare", "--light-presses", "4", "--start-charge-pct", "95"),
        ):
            baseline = run_cli(*base_args)
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            for hundred_flags in (
                ("--compare-start-charge-pct", "100"),
                ("--compare-start-charge-pct", "100", "--compare-start-charge-pct", "100.0"),
            ):
                with self.subTest(base_args=base_args, hundred_flags=hundred_flags):
                    repeated = run_cli(*base_args, *hundred_flags)
                    self.assertEqual(repeated.returncode, 0, repeated.stderr)
                    self.assertEqual(repeated.stdout, baseline.stdout)

        # Direct helper calls with empty or 100%-only compare_start_charge_pcts match default calls.
        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(20), Decimal(5)), "nimh": (Decimal(10), Decimal(3))}
        for kwargs in (
            {},
            {"compare_sleep_ma": (Decimal("0.2"),)},
            {"compare_temperatures": ("winter",)},
            {"compare_usage_patterns": ("moderate",)},
            {
                "compare_sleep_ma": (Decimal("0.2"),),
                "compare_temperatures": ("winter",),
                "compare_usage_patterns": ("moderate",),
            },
        ):
            with self.subTest(kwargs=kwargs):
                default_text = bl._format_profile_comparison(
                    scenarios, self.constants, profiles, derating, **kwargs,
                )
                self.assertEqual(
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating,
                        compare_start_charge_pcts=(), **kwargs,
                    ),
                    default_text,
                )
                self.assertEqual(
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating,
                        compare_start_charge_pcts=(Decimal(100), Decimal("100.0")), **kwargs,
                    ),
                    default_text,
                )

        # Without --profile-compare, --compare-start-charge-pct leaves all other outputs byte-identical.
        for base_args in (
            (),
            ("--light-presses", "4"),
            ("--sleep-ma", "0.2", "--profile", "nimh", "--weekly-rhythm"),
            ("--year-profile", "--away-month", "8", "--usage-patterns"),
            ("--sleep-ma", "0.2", "--start-charge-pct", "95"),
        ):
            with self.subTest(without_compare=base_args):
                baseline = run_cli(*base_args)
                with_start = run_cli(*base_args, "--compare-start-charge-pct", "90")
                self.assertEqual(baseline.returncode, 0, baseline.stderr)
                self.assertEqual(with_start.returncode, 0, with_start.stderr)
                self.assertEqual(with_start.stdout, baseline.stdout)

    def test_cli_profile_compare_start_charge_compares_stated_percentages_and_cross_checks_inputs(self):
        base_args = (
            "--profile", "alkaline", "--light-presses", "4", "--sleep-ma", "0.2",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        main_only = run_cli(*base_args)
        full_cmp = run_cli(*base_args, "--profile-compare")
        start_section = run_cli(*base_args, "--start-charge-pct", "95", "--start-charge-pct", "90")
        compared = run_cli(
            *base_args, "--profile-compare",
            "--compare-start-charge-pct", "90",
            "--compare-start-charge-pct", "95.0",
            "--compare-start-charge-pct", "95",
            "--compare-start-charge-pct", "100",
        )
        self.assertEqual(main_only.returncode, 0, main_only.stderr)
        self.assertEqual(full_cmp.returncode, 0, full_cmp.stderr)
        self.assertEqual(start_section.returncode, 0, start_section.stderr)
        self.assertEqual(compared.returncode, 0, compared.stderr)

        report, combined = compared.stdout.split("\nBattery profile comparison", 1)
        table, crossover = combined.split("\n\nProfile crossover summary", 1)
        self.assertEqual(report, main_only.stdout)
        self.assertNotIn("NiMH AA x5", report)
        self.assertIn("Starting charges compared: 100% (baseline), 95%, 90%.", table)
        self.assertIn(
            "Starting charge offsets counted consumption at installation; "
            "Day 0 means the estimator reports that level or a more severe level at installation.",
            table,
        )
        self.assertIn(
            "and the compared starting charges plus the report's "
            "sleep, divider, self-discharge and temperature derating inputs.",
            crossover,
        )
        lower = combined.lower()
        for word in ("recommend", "prefer", "choose", "better", "best", "should"):
            self.assertNotIn(word, lower)

        # 100% rows match default --profile-compare identically in both table and crossover.
        _, full_combined = full_cmp.stdout.split("\nBattery profile comparison", 1)
        full_table, full_cross = full_combined.split("\n\nProfile crossover summary", 1)
        full_table_rows = [line.strip().split(" | ") for line in full_table.splitlines() if " | " in line][1:]
        full_cross_rows = [line.strip().split(" | ") for line in full_cross.splitlines() if " | " in line][1:]
        got_table_rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line]
        got_cross_rows = [line.strip().split(" | ") for line in crossover.splitlines() if " | " in line]
        self.assertEqual(
            got_table_rows[0],
            ["Scenario", "Starting charge (%)", "Temperature", "Alkaline AA x4", "NiMH AA x5"],
        )
        self.assertEqual(
            got_cross_rows[0],
            [
                "Starting charge (%)", "Temperature",
                "Alkaline AA x4 longer (presses/day)", "NiMH AA x5 longer (presses/day)",
                "Equal (presses/day)", "Crossover (presses/day)",
            ],
        )
        self.assertEqual(len(got_table_rows), 1 + 3 * 3)
        self.assertEqual(len(got_cross_rows), 1 + 3 * 3)
        self.assertEqual(
            [[row[0], row[2], row[3], row[4]] for row in got_table_rows[1:4]],
            full_table_rows,
        )
        self.assertEqual(
            [row[1:] for row in got_cross_rows[1:4]],
            full_cross_rows,
        )

        # Nominal rows match #367 --start-charge-pct identically for both profiles.
        _, sc_table = start_section.stdout.split("\nStarting charge at installation", 1)
        sc_by_pct = {}
        for line in sc_table.splitlines():
            if "% |" in line:
                pct_label, alk_cell, nimh_cell = [part.strip() for part in line.split(" | ")]
                sc_by_pct[pct_label] = [alk_cell.split(" (")[0], nimh_cell.split(" (")[0]]
        for pct_label, row in zip(("100%", "95%", "90%"), got_table_rows[1::3]):
            self.assertEqual(row[1], pct_label)
            self.assertEqual(row[2], "Nominal (20–25 °C)")
            self.assertEqual(row[3:], sc_by_pct[pct_label])

        # Threshold boundaries (40%, 39%, 15%, 14%, 0%) show Day 0 at installation and equal crossover at <=14%.
        thresholds = run_cli(
            "--light-presses", "4", "--profile-compare",
            "--compare-temperature", "nominal",
            "--compare-start-charge-pct", "40",
            "--compare-start-charge-pct", "39",
            "--compare-start-charge-pct", "15",
            "--compare-start-charge-pct", "14",
            "--compare-start-charge-pct", "0",
        )
        self.assertEqual(thresholds.returncode, 0, thresholds.stderr)
        _, th_combined = thresholds.stdout.split("\nBattery profile comparison", 1)
        th_table, th_cross = th_combined.split("\n\nProfile crossover summary", 1)
        th_rows = [line.strip() for line in th_table.splitlines() if " | " in line]
        self.assertEqual(th_rows, [
            "Scenario | Starting charge (%) | Temperature | Alkaline AA x4 | NiMH AA x5",
            "Custom scenario | 100% | Nominal (20–25 °C) | 429 / 608 | 408 / 577",
            "Custom scenario | 40% | Nominal (20–25 °C) | 1 / 179 | 1 / 170",
            "Custom scenario | 39% | Nominal (20–25 °C) | 0 / 172 | 0 / 163",
            "Custom scenario | 15% | Nominal (20–25 °C) | 0 / 1 | 0 / 1",
            "Custom scenario | 14% | Nominal (20–25 °C) | 0 / 0 | 0 / 0",
            "Custom scenario | 0% | Nominal (20–25 °C) | 0 / 0 | 0 / 0",
        ])
        th_cross_rows = [line.strip() for line in th_cross.splitlines() if " | " in line]
        self.assertEqual(th_cross_rows[-3:], [
            "15% | Nominal (20–25 °C) | none | none | 0–100 | none",
            "14% | Nominal (20–25 °C) | none | none | 0–100 | none",
            "0% | Nominal (20–25 °C) | none | none | 0–100 | none",
        ])

        # Composes independently with --start-charge-pct without altering either section.
        both = run_cli(
            "--light-presses", "4", "--sleep-ma", "0.2",
            "--profile-compare", "--compare-start-charge-pct", "95",
            "--start-charge-pct", "90",
        )
        self.assertEqual(both.returncode, 0, both.stderr)
        self.assertIn("Starting charges compared: 100% (baseline), 95%.", both.stdout)
        self.assertIn("\nStarting charge at installation", both.stdout)
        self.assertIn("    90% | 132 / 198 (-26 / -26) | 126 / 188 (-25 / -25)", both.stdout)

    def test_cli_profile_compare_start_charge_combines_with_sleep_temperature_usage_divider_unbounded_and_parsed_costs(self):
        # Exact docs/POWER_BUDGET.md example combining all four --compare-* options.
        base_args = (
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        without_start = run_cli(
            *base_args, "--profile-compare",
            "--compare-usage-pattern", "moderate", "--compare-usage-pattern", "heavy",
            "--compare-sleep-ma", "0.2", "--compare-sleep-ma", "0.5",
            "--compare-temperature", "winter",
        )
        combined_cmp = run_cli(
            *base_args, "--profile-compare",
            "--compare-usage-pattern", "moderate", "--compare-usage-pattern", "heavy",
            "--compare-sleep-ma", "0.2", "--compare-sleep-ma", "0.5",
            "--compare-temperature", "winter",
            "--compare-start-charge-pct", "90",
        )
        self.assertEqual(without_start.returncode, 0, without_start.stderr)
        self.assertEqual(combined_cmp.returncode, 0, combined_cmp.stderr)
        _, comb = combined_cmp.stdout.split("\nBattery profile comparison", 1)
        table, crossover = comb.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Usage patterns compared: Moderate use (4 presses/day, notify off), "
            "Heavy use (10 presses/day, notify off).",
            table,
        )
        self.assertIn("Sleep currents compared: 0 mA (baseline), 0.2 mA, 0.5 mA.", table)
        self.assertIn("Starting charges compared: 100% (baseline), 90%.", table)
        self.assertIn("Temperature compared: Winter (0 °C).", table)
        self.assertIn(
            "and the compared sleep currents and starting charges plus the report's "
            "divider, self-discharge and temperature derating inputs at the compared temperature.",
            crossover,
        )
        table_rows = [line.strip() for line in table.splitlines() if " | " in line]
        self.assertEqual(table_rows, [
            "Scenario | Sleep input (mA) | Sleep drain (mAh/day) | Starting charge (%) | "
            "Temperature | Alkaline AA x4 | NiMH AA x5",
            "Moderate use (4 presses/day, notify off) | 0 | 0 | 100% | Winter (0 °C) | 324 / 459 | 286 / 405",
            "Moderate use (4 presses/day, notify off) | 0 | 0 | 90% | Winter (0 °C) | 270 / 405 | 239 / 358",
            "Moderate use (4 presses/day, notify off) | 0.2 | 4.8 | 100% | Winter (0 °C) | 124 / 176 | 123 / 174",
            "Moderate use (4 presses/day, notify off) | 0.2 | 4.8 | 90% | Winter (0 °C) | 104 / 155 | 102 / 153",
            "Moderate use (4 presses/day, notify off) | 0.5 | 12 | 100% | Winter (0 °C) | 65 / 91 | 66 / 94",
            "Moderate use (4 presses/day, notify off) | 0.5 | 12 | 90% | Winter (0 °C) | 54 / 81 | 55 / 83",
            "Heavy use (10 presses/day, notify off) | 0 | 0 | 100% | Winter (0 °C) | 179 / 254 | 172 / 243",
            "Heavy use (10 presses/day, notify off) | 0 | 0 | 90% | Winter (0 °C) | 150 / 224 | 143 / 215",
            "Heavy use (10 presses/day, notify off) | 0.2 | 4.8 | 100% | Winter (0 °C) | 95 / 134 | 96 / 135",
            "Heavy use (10 presses/day, notify off) | 0.2 | 4.8 | 90% | Winter (0 °C) | 79 / 119 | 80 / 119",
            "Heavy use (10 presses/day, notify off) | 0.5 | 12 | 100% | Winter (0 °C) | 56 / 79 | 58 / 81",
            "Heavy use (10 presses/day, notify off) | 0.5 | 12 | 90% | Winter (0 °C) | 47 / 70 | 48 / 72",
        ])
        cross_rows = [line.strip() for line in crossover.splitlines() if " | " in line]
        self.assertEqual(cross_rows, [
            "Sleep input (mA) | Starting charge (%) | Temperature | Alkaline AA x4 longer (presses/day) | "
            "NiMH AA x5 longer (presses/day) | Equal (presses/day) | Crossover (presses/day)",
            "0 | 100% | Winter (0 °C) | 0–17 | 22–100 | 18–21 | 22 (equal at 18–21)",
            "0 | 90% | Winter (0 °C) | 0–18 | 21, 23–100 | 19–20, 22 | 21 (equal at 19–20)",
            "0.2 | 100% | Winter (0 °C) | 0–5 | 10–100 | 6–9 | 10 (equal at 6–9)",
            "0.2 | 90% | Winter (0 °C) | 0–6 | 9, 11–100 | 7–8, 10 | 9 (equal at 7–8)",
            "0.5 | 100% | Winter (0 °C) | none | 0–100 | none | none",
            "0.5 | 90% | Winter (0 °C) | none | 0–100 | none | none",
        ])

        # Every 100% row matches the comparison without --compare-start-charge-pct identically.
        _, ws_comb = without_start.stdout.split("\nBattery profile comparison", 1)
        ws_tbl, ws_cross = ws_comb.split("\n\nProfile crossover summary", 1)
        ws_tbl_rows = [line.strip() for line in ws_tbl.splitlines() if " | " in line][1:]
        ws_cross_rows = [line.strip() for line in ws_cross.splitlines() if " | " in line][1:]
        self.assertEqual(
            [row.replace(" | 100% | ", " | ") for row in table_rows[1:] if " | 100% | " in row],
            ws_tbl_rows,
        )
        self.assertEqual(
            [row.replace(" | 100% | ", " | ") for row in cross_rows[1:] if " | 100% | " in row],
            ws_cross_rows,
        )

        # Separate divider drain + all four --compare-* options.
        div_cmp = run_cli(
            "--sleep-ma", "0.2", "--divider-drain",
            "--derating-alkaline-pct-at-40c", "5", "--derating-nimh-pct-at-40c", "3",
            "--profile-compare", "--compare-usage-pattern", "moderate",
            "--compare-sleep-ma", "0.5", "--compare-temperature", "summer",
            "--compare-start-charge-pct", "90",
        )
        self.assertEqual(div_cmp.returncode, 0, div_cmp.stderr)
        _, div_comb = div_cmp.stdout.split("\nBattery profile comparison", 1)
        div_tbl, div_cross = div_comb.split("\n\nProfile crossover summary", 1)
        div_rows = [line.strip() for line in div_tbl.splitlines() if " | " in line]
        self.assertEqual(div_rows[0], (
            "Scenario | Board sleep input (mA) | Total standing drain incl. divider (mAh/day) | "
            "Starting charge (%) | Temperature | Alkaline AA x4 | NiMH AA x5"
        ))
        self.assertEqual(len(div_rows), 1 + 2 * 2)
        self.assertIn(
            "Board sleep input (mA) | Starting charge (%) | Temperature | Alkaline AA x4 longer (presses/day)",
            div_cross,
        )

        # Zero-drain unbounded behavior at 100%, 90%, 39% (Low at installation) and 10% (Replace at installation).
        unbounded = run_cli(
            "--timer-wakes", "0", "--sleep-ma", "0.2",
            "--profile-compare", "--compare-sleep-ma", "0", "--compare-temperature", "nominal",
            "--compare-start-charge-pct", "90",
            "--compare-start-charge-pct", "39",
            "--compare-start-charge-pct", "10",
        )
        self.assertEqual(unbounded.returncode, 0, unbounded.stderr)
        _, ub_comb = unbounded.stdout.split("\nBattery profile comparison", 1)
        ub_tbl, ub_cross = ub_comb.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Custom scenario | 0 | 0 | 100% | Nominal (20–25 °C) | unbounded / unbounded | unbounded / unbounded",
            ub_tbl,
        )
        self.assertIn(
            "Custom scenario | 0 | 0 | 90% | Nominal (20–25 °C) | unbounded / unbounded | unbounded / unbounded",
            ub_tbl,
        )
        self.assertIn(
            "Custom scenario | 0 | 0 | 39% | Nominal (20–25 °C) | 0 / unbounded | 0 / unbounded",
            ub_tbl,
        )
        self.assertIn(
            "Custom scenario | 0 | 0 | 10% | Nominal (20–25 °C) | 0 / 0 | 0 / 0",
            ub_tbl,
        )
        self.assertIn("0 | 10% | Nominal (20–25 °C) | none | none | 0–100 | none", ub_cross)

        # Notifications apply from installation when starting below LEVEL_OK_MIN (39%).
        notify_cmp = run_cli(
            "--light-presses", "4", "--notifications", "4", "--profile-compare",
            "--compare-temperature", "nominal", "--compare-start-charge-pct", "39",
        )
        self.assertEqual(notify_cmp.returncode, 0, notify_cmp.stderr)
        notify_scenario = bl.Scenario(
            "Custom scenario", Decimal(4), self.constants.default_timer_wakes_per_day, Decimal(4),
        )
        alk_39 = bl.simulate_lifecycle(self.constants.alkaline, notify_scenario, self.constants, start_charge_pct=39)
        nimh_39 = bl.simulate_lifecycle(self.constants.nimh, notify_scenario, self.constants, start_charge_pct=39)
        self.assertIn(
            f"Custom scenario | 39% | Nominal (20–25 °C) | "
            f"0 / {alk_39.days_to_replace} | 0 / {nimh_39.days_to_replace}",
            notify_cmp.stdout,
        )

        # All 10 default scenarios expand cleanly across 100% + stated starting charge(s).
        all_scenarios = run_cli("--profile-compare", "--compare-start-charge-pct", "90")
        self.assertEqual(all_scenarios.returncode, 0, all_scenarios.stderr)
        _, all_comb = all_scenarios.stdout.split("\nBattery profile comparison", 1)
        all_tbl, _ = all_comb.split("\n\nProfile crossover summary", 1)
        all_rows = [line.strip() for line in all_tbl.splitlines() if " | " in line][1:]
        self.assertEqual(len(all_rows), len(bl.default_scenarios(self.constants)) * 2 * 3)

        # Recomputes dynamically from parsed firmware constants (event cost and thresholds).
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            hdr = (ROOT_DIR / "firmware/battery_estimator.h").read_text(encoding="utf-8")
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_hdr, rep_h = re.subn(r"(okMinPercent\s*=\s*)40\.0f", r"\g<1>50.0f", hdr)
            changed_ino, rep_i1 = re.subn(r"(LEVEL_OK_MIN\s*=\s*)40\.0f", r"\g<1>50.0f", ino)
            changed_ino, rep_i2 = re.subn(r"(MAH_PER_LIGHT_PUSH\s*=\s*)[\d.]+f", r"\g<1>0.8f", changed_ino)
            self.assertEqual((rep_h, rep_i1, rep_i2), (1, 1, 1))
            (fw / "battery_estimator.h").write_text(changed_hdr, encoding="utf-8")
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            parsed = run_cli(
                "--root", tmp, "--profile-compare",
                "--compare-usage-pattern", "moderate",
                "--compare-temperature", "nominal",
                "--compare-start-charge-pct", "45",
            )
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        c_mod = replace(
            self.constants,
            mah_per_light_push=Decimal("0.8"),
            level_ok_min=Decimal("50.0"),
        )
        _, _, mod_s, _ = bl._usage_pattern_scenarios(c_mod, Decimal(0), Decimal(0))
        alk_45 = bl.simulate_lifecycle(c_mod.alkaline, mod_s, c_mod, start_charge_pct=45)
        nimh_45 = bl.simulate_lifecycle(c_mod.nimh, mod_s, c_mod, start_charge_pct=45)
        self.assertEqual((alk_45.days_to_low, nimh_45.days_to_low), (0, 0))
        self.assertIn(
            f"Moderate use (4 presses/day, notify off) | 45% | Nominal (20–25 °C) | "
            f"0 / {alk_45.days_to_replace} | 0 / {nimh_45.days_to_replace}",
            parsed.stdout,
        )

    def test_cli_profile_compare_start_charge_rejects_invalid_values(self):
        for bad in ("-1", "-0.1", "100.1", "101", "NaN", "Infinity", "-inf", "abc", "1e12", ""):
            for flags in (("--profile-compare",), ()):
                with self.subTest(bad=bad, flags=flags):
                    out = run_cli(*flags, f"--compare-start-charge-pct={bad}")
                    self.assertEqual(out.returncode, 2)
                    self.assertIn("INVALID: --compare-start-charge-pct", out.stderr)
                    self.assertEqual(out.stdout, "")

        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(0), Decimal(0)), "nimh": (Decimal(0), Decimal(0))}
        for bad in (
            -1, Decimal("-0.1"), Decimal("100.1"), 101,
            Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity"),
            True, False, "abc", "", None,
        ):
            with self.subTest(direct_bad=bad):
                with self.assertRaises(ValueError):
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating, compare_start_charge_pcts=(bad,),
                    )

    def test_cli_profile_compare_divider_default_and_without_flag_reproduce_existing_outputs(self):
        # Matching only the report's divider drain reproduces the default comparison output byte-identically.
        for base_args, same_divider_flags in (
            (("--profile-compare",), (("--compare-divider-drain-ma", "0"), ("--compare-divider-drain-ma", "0.0"))),
            (("--profile-compare", "--light-presses", "4", "--sleep-ma", "0.2"),
             (("--compare-divider-drain-ma", "0"), ("--compare-divider-drain-ma", "0", "--compare-divider-drain-ma", "0.0"))),
            (("--profile-compare", "--light-presses", "4", "--divider-drain"),
             (("--compare-divider-drain",),)),
            (("--profile-compare", "--light-presses", "4",
              "--divider-top-ohm", "110000", "--divider-bottom-ohm", "90000", "--divider-drain"),
             (("--compare-divider-drain",), ("--compare-divider-drain-ma", "0.03"),
              ("--compare-divider-drain", "--compare-divider-drain-ma", "0.030"))),
            (("--profile-compare", "--light-presses", "4", "--divider-drain-ma", "0.05"),
             (("--compare-divider-drain-ma", "0.05"), ("--compare-divider-drain-ma", "0.050"))),
            (("--profile-compare", "--compare-usage-pattern", "moderate",
              "--compare-sleep-ma", "0.2", "--compare-temperature", "winter",
              "--compare-start-charge-pct", "90",
              "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10"),
             (("--compare-divider-drain-ma", "0"),)),
            (("--profile-compare", "--divider-drain", "--compare-usage-pattern", "moderate",
              "--compare-sleep-ma", "0.2", "--compare-temperature", "winter",
              "--compare-start-charge-pct", "90",
              "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10"),
             (("--compare-divider-drain",),)),
        ):
            baseline = run_cli(*base_args)
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            for divider_flags in same_divider_flags:
                with self.subTest(base_args=base_args, divider_flags=divider_flags):
                    repeated = run_cli(*base_args, *divider_flags)
                    self.assertEqual(repeated.returncode, 0, repeated.stderr)
                    self.assertEqual(repeated.stdout, baseline.stdout)

        # Direct helper calls with empty or baseline-only compare_divider_drain_ma match default calls.
        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(20), Decimal(5)), "nimh": (Decimal(10), Decimal(3))}
        for kwargs in (
            {},
            {"compare_sleep_ma": (Decimal("0.2"),)},
            {"compare_temperatures": ("winter",)},
            {"compare_usage_patterns": ("moderate",)},
            {"compare_start_charge_pcts": (Decimal(90),)},
            {
                "compare_sleep_ma": (Decimal("0.2"),),
                "compare_temperatures": ("winter",),
                "compare_usage_patterns": ("moderate",),
                "compare_start_charge_pcts": (Decimal(90),),
            },
        ):
            with self.subTest(kwargs=kwargs):
                default_text = bl._format_profile_comparison(
                    scenarios, self.constants, profiles, derating, **kwargs,
                )
                self.assertEqual(
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating,
                        compare_divider_drain_ma=(), **kwargs,
                    ),
                    default_text,
                )
                self.assertEqual(
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating,
                        compare_divider_drain_ma=(Decimal(0), Decimal("0.0")), **kwargs,
                    ),
                    default_text,
                )

        # Without --profile-compare, --compare-divider-drain and --compare-divider-drain-ma
        # leave all other outputs byte-identical.
        for base_args in (
            (),
            ("--light-presses", "4"),
            ("--sleep-ma", "0.2", "--profile", "nimh", "--weekly-rhythm"),
            ("--year-profile", "--away-month", "8", "--usage-patterns"),
            ("--sleep-ma", "0.2", "--divider-drain", "--storage-months", "6"),
        ):
            baseline = run_cli(*base_args)
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            for extra in (
                ("--compare-divider-drain",),
                ("--compare-divider-drain-ma", "0.05"),
                ("--compare-divider-drain", "--compare-divider-drain-ma", "0.05"),
            ):
                with self.subTest(without_compare=base_args, extra=extra):
                    with_div = run_cli(*base_args, *extra)
                    self.assertEqual(with_div.returncode, 0, with_div.stderr)
                    self.assertEqual(with_div.stdout, baseline.stdout)

    def test_cli_profile_compare_divider_compares_stated_drains_and_cross_checks_inputs(self):
        base_args = (
            "--profile", "alkaline", "--light-presses", "4", "--sleep-ma", "0.2",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        main_only = run_cli(*base_args)
        compared = run_cli(
            *base_args, "--profile-compare",
            "--compare-divider-drain-ma", "0.05",
            "--compare-divider-drain",
            "--compare-divider-drain-ma", "0.050",
            "--compare-divider-drain-ma", "0",
        )
        self.assertEqual(main_only.returncode, 0, main_only.stderr)
        self.assertEqual(compared.returncode, 0, compared.stderr)

        report, combined = compared.stdout.split("\nBattery profile comparison", 1)
        table, crossover = combined.split("\n\nProfile crossover summary", 1)
        self.assertEqual(report, main_only.stdout)
        self.assertNotIn("NiMH AA x5", report)
        self.assertIn("Divider standing drains compared: 0 mA (baseline), 0.0272727 mA, 0.05 mA.", table)
        self.assertIn(
            "Nonzero divider drain is added separately to the sleep input (board-only sleep); "
            "0 mA excludes a separate divider component.",
            table,
        )
        self.assertIn(
            "and the compared divider drains plus the report's "
            "sleep, self-discharge and temperature derating inputs.",
            crossover,
        )
        lower = combined.lower()
        for word in ("recommend", "prefer", "choose", "better", "best", "should"):
            self.assertNotIn(word, lower)

        got_table_rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line]
        got_cross_rows = [line.strip().split(" | ") for line in crossover.splitlines() if " | " in line]
        self.assertEqual(
            got_table_rows[0],
            ["Scenario", "Divider drain (mA)", "Divider drain (mAh/day)",
             "Temperature", "Alkaline AA x4", "NiMH AA x5"],
        )
        self.assertEqual(
            got_cross_rows[0],
            [
                "Divider drain (mA)", "Temperature",
                "Alkaline AA x4 longer (presses/day)", "NiMH AA x5 longer (presses/day)",
                "Equal (presses/day)", "Crossover (presses/day)",
            ],
        )
        self.assertEqual(len(got_table_rows), 1 + 3 * 3)
        self.assertEqual(len(got_cross_rows), 1 + 3 * 3)
        self.assertEqual(
            [(row[1], row[2]) for row in got_table_rows[1::3]],
            [("0", "0"), ("0.0272727", "0.654545"), ("0.05", "1.2")],
        )

        # Cross-check every compared divider drain against standalone --profile-compare.
        for index, div_flags in enumerate((
            (),
            ("--divider-drain",),
            ("--divider-drain-ma", "0.05"),
        )):
            standalone = run_cli(*base_args, *div_flags, "--profile-compare")
            self.assertEqual(standalone.returncode, 0, standalone.stderr)
            _, st_combined = standalone.stdout.split("\nBattery profile comparison", 1)
            st_table, st_cross = st_combined.split("\n\nProfile crossover summary", 1)
            st_table_rows = [line.strip().split(" | ") for line in st_table.splitlines() if " | " in line][1:]
            st_cross_rows = [line.strip().split(" | ") for line in st_cross.splitlines() if " | " in line][1:]
            slice_table = got_table_rows[1 + 3 * index:1 + 3 * (index + 1)]
            slice_cross = got_cross_rows[1 + 3 * index:1 + 3 * (index + 1)]
            for got, expected in zip(slice_table, st_table_rows):
                self.assertEqual([got[0], got[3], got[4], got[5]], expected)
            for got, expected in zip(slice_cross, st_cross_rows):
                self.assertEqual(got[1:], expected)

        # Nonzero report baseline (--divider-drain) labels the nominal estimate as baseline and sorts ascending.
        from_nominal = run_cli(
            *base_args, "--divider-drain", "--profile-compare",
            "--compare-divider-drain-ma", "0", "--compare-divider-drain-ma", "0.05",
        )
        self.assertEqual(from_nominal.returncode, 0, from_nominal.stderr)
        self.assertIn("Divider standing drains compared: 0 mA, 0.0272727 mA (baseline), 0.05 mA.", from_nominal.stdout)

        # Custom U5 resistor pair feeds --compare-divider-drain without enabling divider drain on the main report.
        resistor_args = (
            "--light-presses", "4", "--sleep-ma", "0.2",
            "--divider-top-ohm", "110000", "--divider-bottom-ohm", "90000",
        )
        resistor_cmp = run_cli(*resistor_args, "--profile-compare", "--compare-divider-drain")
        resistor_standalone = run_cli(*resistor_args, "--divider-drain", "--profile-compare")
        self.assertEqual(resistor_cmp.returncode, 0, resistor_cmp.stderr)
        self.assertEqual(resistor_standalone.returncode, 0, resistor_standalone.stderr)
        res_report, res_combined = resistor_cmp.stdout.split("\nBattery profile comparison", 1)
        res_table, res_tail = res_combined.split("\n\nProfile crossover summary", 1)
        res_cross, res_ratio = res_tail.split("\n\nDivider-ratio error sensitivity", 1)
        self.assertIn("0.03 mA | 0.72 mAh/day excluded", res_report)
        self.assertIn("Divider standing drains compared: 0 mA (baseline), 0.03 mA.", res_table)
        res_rows = [line.strip().split(" | ") for line in res_table.splitlines() if " | " in line][1:]
        _, st_res_combined = resistor_standalone.stdout.split("\nBattery profile comparison", 1)
        st_res_table, st_res_tail = st_res_combined.split("\n\nProfile crossover summary", 1)
        st_res_cross, _ = st_res_tail.split("\n\nDivider-ratio error sensitivity", 1)
        st_res_rows = [line.strip().split(" | ") for line in st_res_table.splitlines() if " | " in line][1:]
        st_res_cross_rows = [line.strip().split(" | ") for line in st_res_cross.splitlines() if " | " in line][1:]
        res_cross_rows = [line.strip().split(" | ") for line in res_cross.splitlines() if " | " in line][1:]
        self.assertEqual(len(res_cross_rows), 6)
        self.assertIn("+1.01010% (resistor pair)", res_ratio)
        self.assertEqual([(r[1], r[2]) for r in res_rows[3:]], [("0.03", "0.72")] * 3)
        for got, expected in zip(res_rows[3:], st_res_rows):
            self.assertEqual([got[0], got[3], got[4], got[5]], expected)
        for got, expected in zip(res_cross_rows[3:], st_res_cross_rows):
            self.assertEqual(got[1:], expected)

    def test_cli_profile_compare_divider_combines_with_sleep_temperature_usage_start_charge_unbounded_and_parsed_costs(self):
        # Exact docs/POWER_BUDGET.md example combining all five --compare-* options.
        base_args = (
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        four_flags = (
            "--profile-compare",
            "--compare-usage-pattern", "moderate", "--compare-usage-pattern", "heavy",
            "--compare-sleep-ma", "0.2", "--compare-sleep-ma", "0.5",
            "--compare-temperature", "winter",
            "--compare-start-charge-pct", "90",
        )
        without_div = run_cli(*base_args, *four_flags)
        with_nominal_report_div = run_cli(*base_args, "--divider-drain", *four_flags)
        combined_cmp = run_cli(
            *base_args, *four_flags,
            "--compare-divider-drain", "--compare-divider-drain-ma", "0.05",
        )
        self.assertEqual(without_div.returncode, 0, without_div.stderr)
        self.assertEqual(with_nominal_report_div.returncode, 0, with_nominal_report_div.stderr)
        self.assertEqual(combined_cmp.returncode, 0, combined_cmp.stderr)

        _, comb = combined_cmp.stdout.split("\nBattery profile comparison", 1)
        table, crossover = comb.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Usage patterns compared: Moderate use (4 presses/day, notify off), "
            "Heavy use (10 presses/day, notify off).",
            table,
        )
        self.assertIn(
            "Sleep currents compared (board sleep inputs; combined with each compared divider drain): "
            "0 mA (baseline), 0.2 mA, 0.5 mA.",
            table,
        )
        self.assertIn("Divider standing drains compared: 0 mA (baseline), 0.0272727 mA, 0.05 mA.", table)
        self.assertIn("Starting charges compared: 100% (baseline), 90%.", table)
        self.assertIn("Temperature compared: Winter (0 °C).", table)
        self.assertIn(
            "and the compared sleep currents, divider drains and starting charges plus the report's "
            "self-discharge and temperature derating inputs at the compared temperature.",
            crossover,
        )

        table_rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line]
        cross_rows = [line.strip().split(" | ") for line in crossover.splitlines() if " | " in line]
        self.assertEqual(table_rows[0], [
            "Scenario", "Board sleep input (mA)", "Divider drain (mA)",
            "Total standing drain incl. divider (mAh/day)", "Starting charge (%)",
            "Temperature", "Alkaline AA x4", "NiMH AA x5",
        ])
        self.assertEqual(cross_rows[0], [
            "Board sleep input (mA)", "Divider drain (mA)", "Starting charge (%)",
            "Temperature", "Alkaline AA x4 longer (presses/day)",
            "NiMH AA x5 longer (presses/day)", "Equal (presses/day)", "Crossover (presses/day)",
        ])
        self.assertEqual(len(table_rows), 1 + 2 * 3 * 3 * 2)
        self.assertEqual(len(cross_rows), 1 + 3 * 3 * 2)

        # Every 0 mA divider row matches the 4-option run without divider drain identically.
        _, wd_comb = without_div.stdout.split("\nBattery profile comparison", 1)
        wd_tbl, wd_cross = wd_comb.split("\n\nProfile crossover summary", 1)
        wd_tbl_rows = [line.strip().split(" | ") for line in wd_tbl.splitlines() if " | " in line][1:]
        wd_cross_rows = [line.strip().split(" | ") for line in wd_cross.splitlines() if " | " in line][1:]
        self.assertEqual(
            [[r[0], r[1], r[3], r[4], r[5], r[6], r[7]] for r in table_rows[1:] if r[2] == "0"],
            wd_tbl_rows,
        )
        self.assertEqual(
            [[r[0], *r[2:]] for r in cross_rows[1:] if r[1] == "0"],
            wd_cross_rows,
        )

        # Every 0.0272727 mA divider row matches the 4-option run with --divider-drain identically.
        _, nd_comb = with_nominal_report_div.stdout.split("\nBattery profile comparison", 1)
        nd_tbl, nd_cross = nd_comb.split("\n\nProfile crossover summary", 1)
        nd_tbl_rows = [line.strip().split(" | ") for line in nd_tbl.splitlines() if " | " in line][1:]
        nd_cross_rows = [line.strip().split(" | ") for line in nd_cross.splitlines() if " | " in line][1:]
        self.assertEqual(
            [[r[0], r[1], r[3], r[4], r[5], r[6], r[7]] for r in table_rows[1:] if r[2] == "0.0272727"],
            nd_tbl_rows,
        )
        self.assertEqual(
            [[r[0], *r[2:]] for r in cross_rows[1:] if r[1] == "0.0272727"],
            nd_cross_rows,
        )

        # Pairwise combinations verify crossover prose and headers.
        sleep_div = run_cli(
            "--light-presses", "4", "--profile-compare",
            "--compare-sleep-ma", "0.2", "--compare-divider-drain",
            "--compare-temperature", "nominal",
        )
        self.assertEqual(sleep_div.returncode, 0, sleep_div.stderr)
        self.assertIn(
            "and the compared sleep currents and divider drains plus the report's "
            "self-discharge and temperature derating inputs at the compared temperature.",
            sleep_div.stdout,
        )
        self.assertIn(
            "Scenario | Board sleep input (mA) | Divider drain (mA) | "
            "Total standing drain incl. divider (mAh/day) | Temperature | Alkaline AA x4 | NiMH AA x5",
            sleep_div.stdout,
        )
        self.assertIn("Custom scenario | 0.2 | 0 | 4.8 | Nominal (20–25 °C)", sleep_div.stdout)
        self.assertIn("Custom scenario | 0.2 | 0.0272727 | 5.454545 | Nominal (20–25 °C)", sleep_div.stdout)

        div_start = run_cli(
            "--light-presses", "4", "--profile-compare",
            "--compare-divider-drain", "--compare-start-charge-pct", "90",
            "--compare-temperature", "nominal",
        )
        self.assertEqual(div_start.returncode, 0, div_start.stderr)
        self.assertIn(
            "and the compared divider drains and starting charges plus the report's "
            "sleep, self-discharge and temperature derating inputs at the compared temperature.",
            div_start.stdout,
        )
        self.assertIn(
            "Scenario | Divider drain (mA) | Divider drain (mAh/day) | Starting charge (%) | "
            "Temperature | Alkaline AA x4 | NiMH AA x5",
            div_start.stdout,
        )

        # Preserves --compare-s abbreviation alongside --compare-divider-drain*.
        abbrev = run_cli(
            "--profile-compare", "--compare-s=0.2",
            "--compare-divider-drain", "--compare-temperature", "nominal",
        )
        full_opt = run_cli(
            "--profile-compare", "--compare-sleep-ma", "0.2",
            "--compare-divider-drain", "--compare-temperature", "nominal",
        )
        self.assertEqual(abbrev.returncode, 0, abbrev.stderr)
        self.assertEqual(abbrev.stdout, full_opt.stdout)

        # Zero-drain unbounded vs finite baseline divider drain.
        unbounded = run_cli(
            "--timer-wakes", "0", "--divider-drain",
            "--profile-compare", "--compare-divider-drain-ma", "0",
            "--compare-temperature", "nominal",
        )
        self.assertEqual(unbounded.returncode, 0, unbounded.stderr)
        _, ub_comb = unbounded.stdout.split("\nBattery profile comparison", 1)
        ub_tbl, ub_cross = ub_comb.split("\n\nProfile crossover summary", 1)
        self.assertIn("Divider standing drains compared: 0 mA, 0.0272727 mA (baseline).", ub_tbl)
        self.assertIn(
            "Custom scenario | 0 | 0 | Nominal (20–25 °C) | unbounded / unbounded | unbounded / unbounded",
            ub_tbl,
        )
        self.assertIn("0 | Nominal (20–25 °C) | 1–100 | none | 0 | none", ub_cross)
        self.assertIn("0.0272727 | Nominal (20–25 °C) | 0–100 | none | none | none", ub_cross)

        # All 10 default scenarios expand cleanly across baseline + stated divider drain.
        all_scenarios = run_cli("--profile-compare", "--compare-divider-drain")
        self.assertEqual(all_scenarios.returncode, 0, all_scenarios.stderr)
        _, all_comb = all_scenarios.stdout.split("\nBattery profile comparison", 1)
        all_tbl, _ = all_comb.split("\n\nProfile crossover summary", 1)
        all_rows = [line.strip().split(" | ") for line in all_tbl.splitlines() if " | " in line][1:]
        self.assertEqual(len(all_rows), len(bl.default_scenarios(self.constants)) * 2 * 3)

        # Recomputes dynamically from parsed firmware constants.
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, replacements = re.subn(r"(MAH_PER_LIGHT_PUSH\s*=\s*)[\d.]+f", r"\g<1>0.8f", ino)
            self.assertEqual(replacements, 1)
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            parsed = run_cli(
                "--root", tmp, "--profile-compare",
                "--compare-usage-pattern", "moderate",
                "--compare-temperature", "nominal",
                "--compare-divider-drain-ma", "0.05",
            )
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        c_mod = replace(self.constants, mah_per_light_push=Decimal("0.8"))
        _, _, mod_s, _ = bl._usage_pattern_scenarios(c_mod, Decimal(0), Decimal("0.05"))
        alk_div = bl.simulate_lifecycle(c_mod.alkaline, mod_s, c_mod)
        nimh_div = bl.simulate_lifecycle(c_mod.nimh, mod_s, c_mod)
        self.assertIn(
            f"Moderate use (4 presses/day, notify off) | 0.05 | 1.2 | Nominal (20–25 °C) | "
            f"{alk_div.days_to_low} / {alk_div.days_to_replace} | "
            f"{nimh_div.days_to_low} / {nimh_div.days_to_replace}",
            parsed.stdout,
        )

    def test_cli_profile_compare_divider_distinguishes_drains_that_round_alike(self):
        drains = ("0.000010000011", "0.000010000019")
        out = run_cli(
            "--timer-wakes", "0", "--profile-compare", "--compare-temperature", "nominal",
            "--compare-divider-drain-ma", drains[0], "--compare-divider-drain-ma", drains[1],
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        _, comparison = out.stdout.split("\nBattery profile comparison", 1)
        table, crossover = comparison.split("\n\nProfile crossover summary", 1)
        self.assertIn(f"Divider standing drains compared: 0 mA (baseline), {drains[0]} mA, {drains[1]} mA.", table)
        rows = [line.strip().split(" | ") for line in table.splitlines() if line.startswith("    Custom scenario |")]
        self.assertEqual([row[1] for row in rows], ["0", *drains])
        for first, second in zip(rows[1][-2:], rows[2][-2:]):
            self.assertNotEqual(first, second)
        for drain in drains:
            self.assertIn(f"    {drain} | Nominal (20–25 °C)", crossover)

    def test_cli_profile_compare_divider_rejects_invalid_values(self):
        for bad in ("-1", "-0.1", "abc", "nan", "inf", "-inf", "1e12", ""):
            for flags in (("--profile-compare",), ()):
                with self.subTest(bad=bad, flags=flags):
                    out = run_cli(*flags, f"--compare-divider-drain-ma={bad}")
                    self.assertEqual(out.returncode, 2)
                    self.assertIn("INVALID: --compare-divider-drain-ma", out.stderr)
                    self.assertEqual(out.stdout, "")

        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(0), Decimal(0)), "nimh": (Decimal(0), Decimal(0))}
        for bad in (
            -1, Decimal("-0.1"), Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity"),
            bl.MAX_CLI_VALUE + 1, True, False, "abc", "", None,
        ):
            with self.subTest(direct_bad=bad):
                with self.assertRaises(ValueError):
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating, compare_divider_drain_ma=(bad,),
                    )

    def test_cli_profile_compare_cadence_default_and_without_flag_reproduce_existing_outputs(self):
        # Matching every compared scenario's notification rate reproduces the default output byte-identically.
        for base_args, same_cadence_flags in (
            (("--profile-compare", "--light-presses", "4"),
             (("--compare-notification-cadence", "0"), ("--compare-notification-cadence", "0.0"),
              ("--compare-notification-cadence", "0", "--compare-notification-cadence", "0.0"))),
            (("--profile-compare", "--light-presses", "4", "--notifications", "4"),
             (("--compare-notification-cadence", "4"), ("--compare-notification-cadence", "4.0"))),
            (("--profile-compare", "--compare-usage-pattern", "moderate"),
             (("--compare-notification-cadence", "0"),)),
            (("--profile-compare", "--compare-usage-pattern", "moderate", "--compare-usage-pattern", "heavy",
              "--compare-sleep-ma", "0.2", "--compare-divider-drain",
              "--compare-temperature", "winter", "--compare-start-charge-pct", "90",
              "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10"),
             (("--compare-notification-cadence", "0"), ("--compare-notification-cadence", "0.0"))),
        ):
            baseline = run_cli(*base_args)
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            for cadence_flags in same_cadence_flags:
                with self.subTest(base_args=base_args, cadence_flags=cadence_flags):
                    repeated = run_cli(*base_args, *cadence_flags)
                    self.assertEqual(repeated.returncode, 0, repeated.stderr)
                    self.assertEqual(repeated.stdout, baseline.stdout)

        # Direct helper calls with empty or baseline-only compare_notification_cadences match default calls.
        scenarios = bl.default_scenarios(self.constants)
        uniform_scenarios = (scenarios[2],)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(20), Decimal(5)), "nimh": (Decimal(10), Decimal(3))}
        for kwargs in (
            {},
            {"compare_sleep_ma": (Decimal("0.2"),)},
            {"compare_temperatures": ("winter",)},
            {"compare_usage_patterns": ("moderate",)},
            {"compare_start_charge_pcts": (Decimal(90),)},
            {"compare_divider_drain_ma": (Decimal("0.05"),)},
            {
                "compare_sleep_ma": (Decimal("0.2"),),
                "compare_temperatures": ("winter",),
                "compare_usage_patterns": ("moderate",),
                "compare_start_charge_pcts": (Decimal(90),),
                "compare_divider_drain_ma": (Decimal("0.05"),),
            },
        ):
            with self.subTest(kwargs=kwargs):
                default_text = bl._format_profile_comparison(
                    scenarios, self.constants, profiles, derating, **kwargs,
                )
                self.assertEqual(
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating,
                        compare_notification_cadences=(), **kwargs,
                    ),
                    default_text,
                )
                uniform_default = bl._format_profile_comparison(
                    uniform_scenarios, self.constants, profiles, derating, **kwargs,
                )
                self.assertEqual(
                    bl._format_profile_comparison(
                        uniform_scenarios, self.constants, profiles, derating,
                        compare_notification_cadences=(Decimal(0), Decimal("0.0")), **kwargs,
                    ),
                    uniform_default,
                )

        # Without --profile-compare, --compare-notification-cadence leaves all other outputs byte-identical.
        for base_args in (
            (),
            ("--light-presses", "4"),
            ("--sleep-ma", "0.2", "--profile", "nimh", "--weekly-rhythm"),
            ("--year-profile", "--away-month", "8", "--usage-patterns"),
            ("--sleep-ma", "0.2", "--notification-cadence"),
        ):
            baseline = run_cli(*base_args)
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            for extra in (
                ("--compare-notification-cadence", "1"),
                ("--compare-notification-cadence", "4", "--compare-notification-cadence", "24"),
            ):
                with self.subTest(without_compare=base_args, extra=extra):
                    with_cadence = run_cli(*base_args, *extra)
                    self.assertEqual(with_cadence.returncode, 0, with_cadence.stderr)
                    self.assertEqual(with_cadence.stdout, baseline.stdout)

    def test_cli_profile_compare_cadence_compares_stated_cadences_and_cross_checks_inputs(self):
        base_args = (
            "--profile", "alkaline", "--light-presses", "4", "--sleep-ma", "0.2",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        main_only = run_cli(*base_args)
        compared = run_cli(
            *base_args, "--profile-compare",
            "--compare-notification-cadence", "24",
            "--compare-notification-cadence", "1",
            "--compare-notification-cadence", "4",
            "--compare-notification-cadence", "4.0",
            "--compare-notification-cadence", "0",
        )
        self.assertEqual(main_only.returncode, 0, main_only.stderr)
        self.assertEqual(compared.returncode, 0, compared.stderr)

        report, combined = compared.stdout.split("\nBattery profile comparison", 1)
        table, crossover = combined.split("\n\nProfile crossover summary", 1)
        self.assertEqual(report, main_only.stdout)
        self.assertNotIn("NiMH AA x5", report)
        self.assertIn(
            "Notification cadences compared (attempts/day once Low/Replace): "
            "0/day (baseline), 1/day, 4/day, 24/day.",
            table,
        )
        self.assertIn(
            "Each assumed notification attempt adds 1.5 mAh from the placeholder notification cost, "
            "starting on the day the estimator reaches Low.",
            table,
        )
        self.assertIn(
            "Sweeps 0–100 light presses/day (step 1) with timer 4/day, lock 0/day, "
            "and the compared notification cadences plus the report's "
            "sleep, divider, self-discharge and temperature derating inputs.",
            crossover,
        )
        lower = combined.lower()
        for word in ("recommend", "prefer", "choose", "better", "best", "should"):
            self.assertNotIn(word, lower)

        got_table_rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line]
        got_cross_rows = [line.strip().split(" | ") for line in crossover.splitlines() if " | " in line]
        self.assertEqual(
            got_table_rows[0],
            ["Baseline scenario", "Notification cadence (attempts/day)", "Added drain once Low/Replace (mAh/day)",
             "Temperature", "Alkaline AA x4", "NiMH AA x5"],
        )
        self.assertEqual(
            got_cross_rows[0],
            [
                "Notification cadence (attempts/day)", "Temperature",
                "Alkaline AA x4 longer (presses/day)", "NiMH AA x5 longer (presses/day)",
                "Equal (presses/day)", "Crossover (presses/day)",
            ],
        )
        self.assertEqual(len(got_table_rows), 1 + 4 * 3)
        self.assertEqual(len(got_cross_rows), 1 + 4 * 3)
        self.assertEqual(
            [(row[1], row[2]) for row in got_table_rows[1::3]],
            [("0", "0"), ("1", "1.5"), ("4", "6"), ("24", "36")],
        )

        # Cross-check every compared cadence against standalone --notifications N --profile-compare.
        for index, cadence in enumerate(("0", "1", "4", "24")):
            standalone = run_cli(*base_args, "--notifications", cadence, "--profile-compare")
            self.assertEqual(standalone.returncode, 0, standalone.stderr)
            _, st_combined = standalone.stdout.split("\nBattery profile comparison", 1)
            st_table, st_cross = st_combined.split("\n\nProfile crossover summary", 1)
            st_table_rows = [line.strip().split(" | ") for line in st_table.splitlines() if " | " in line][1:]
            st_cross_rows = [line.strip().split(" | ") for line in st_cross.splitlines() if " | " in line][1:]
            slice_table = got_table_rows[1 + 3 * index:1 + 3 * (index + 1)]
            slice_cross = got_cross_rows[1 + 3 * index:1 + 3 * (index + 1)]
            for got, expected in zip(slice_table, st_table_rows):
                self.assertEqual([got[0], got[3], got[4], got[5]], expected)
            for got, expected in zip(slice_cross, st_cross_rows):
                self.assertEqual(got[1:], expected)

        # Cross-check built-in moderate usage + #303 cadences (0, 1, 4, 24) against --notification-cadence.
        cadence_303 = run_cli("--notification-cadence")
        cmp_303 = run_cli(
            "--profile-compare", "--compare-usage-pattern", "moderate",
            "--compare-temperature", "nominal",
            "--compare-notification-cadence", "1",
            "--compare-notification-cadence", "4",
            "--compare-notification-cadence", "24",
        )
        self.assertEqual(cadence_303.returncode, 0, cadence_303.stderr)
        self.assertEqual(cmp_303.returncode, 0, cmp_303.stderr)
        _, table_303 = cadence_303.stdout.split("\nNotification cadence", 1)
        rows_303 = [line.strip().split(" | ") for line in table_303.splitlines() if " | " in line][1:]
        _, cmp_303_body = cmp_303.stdout.split("\nBattery profile comparison", 1)
        cmp_303_tbl, _ = cmp_303_body.split("\n\nProfile crossover summary", 1)
        cmp_303_rows = [line.strip().split(" | ") for line in cmp_303_tbl.splitlines() if " | " in line][1:]
        self.assertEqual(len(cmp_303_rows), len(rows_303))
        for got, ref in zip(cmp_303_rows, rows_303):
            self.assertEqual(got[1], ref[0])
            self.assertEqual(got[2], ref[1])
            self.assertEqual(got[4], ref[2].split(" (", 1)[0])
            self.assertEqual(got[5], ref[3].split(" (", 1)[0])

        # Nonzero report baseline (--notifications 4) labels 4/day as baseline and sorts ascending.
        from_four = run_cli(
            *base_args, "--notifications", "4", "--profile-compare",
            "--compare-notification-cadence", "0", "--compare-notification-cadence", "24",
        )
        self.assertEqual(from_four.returncode, 0, from_four.stderr)
        self.assertIn(
            "Notification cadences compared (attempts/day once Low/Replace): "
            "0/day, 4/day (baseline), 24/day.",
            from_four.stdout,
        )

    def test_cli_profile_compare_cadence_combines_with_all_compare_options_unbounded_and_parsed_costs(self):
        # Exact docs/POWER_BUDGET.md example combining all six --compare-* options.
        base_args = (
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        five_flags = (
            "--profile-compare",
            "--compare-usage-pattern", "moderate", "--compare-usage-pattern", "heavy",
            "--compare-sleep-ma", "0.2", "--compare-sleep-ma", "0.5",
            "--compare-divider-drain", "--compare-divider-drain-ma", "0.05",
            "--compare-temperature", "winter",
            "--compare-start-charge-pct", "90",
        )
        without_cadence = run_cli(*base_args, *five_flags)
        combined_cmp = run_cli(
            *base_args, *five_flags,
            "--compare-notification-cadence", "1",
            "--compare-notification-cadence", "4",
        )
        self.assertEqual(without_cadence.returncode, 0, without_cadence.stderr)
        self.assertEqual(combined_cmp.returncode, 0, combined_cmp.stderr)

        _, comb = combined_cmp.stdout.split("\nBattery profile comparison", 1)
        table, crossover = comb.split("\n\nProfile crossover summary", 1)
        self.assertIn("4 timer wakes/day from firmware and zero lock cycles", table)
        self.assertIn("The cadence column gives the notification rate used for each row.", table)
        self.assertIn(
            "Baseline usage patterns compared: Moderate use (4 presses/day, notify off), "
            "Heavy use (10 presses/day, notify off).",
            table,
        )
        self.assertIn(
            "Sleep currents compared (board sleep inputs; combined with each compared divider drain): "
            "0 mA (baseline), 0.2 mA, 0.5 mA.",
            table,
        )
        self.assertIn("Divider standing drains compared: 0 mA (baseline), 0.0272727 mA, 0.05 mA.", table)
        self.assertIn("Starting charges compared: 100% (baseline), 90%.", table)
        self.assertIn(
            "Notification cadences compared (attempts/day once Low/Replace): 0/day (baseline), 1/day, 4/day.",
            table,
        )
        self.assertIn("Temperature compared: Winter (0 °C).", table)
        self.assertIn(
            "Sweeps 0–100 light presses/day (step 1) with timer 4/day, lock 0/day, "
            "and the compared sleep currents, divider drains, starting charges and notification cadences "
            "plus the report's self-discharge and temperature derating inputs at the compared temperature.",
            crossover,
        )

        table_rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line]
        cross_rows = [line.strip().split(" | ") for line in crossover.splitlines() if " | " in line]
        self.assertEqual(table_rows[0], [
            "Baseline scenario", "Board sleep input (mA)", "Divider drain (mA)",
            "Total standing drain incl. divider (mAh/day)", "Starting charge (%)",
            "Notification cadence (attempts/day)", "Added drain once Low/Replace (mAh/day)",
            "Temperature", "Alkaline AA x4", "NiMH AA x5",
        ])
        self.assertEqual(cross_rows[0], [
            "Board sleep input (mA)", "Divider drain (mA)", "Starting charge (%)",
            "Notification cadence (attempts/day)", "Temperature",
            "Alkaline AA x4 longer (presses/day)", "NiMH AA x5 longer (presses/day)",
            "Equal (presses/day)", "Crossover (presses/day)",
        ])
        self.assertEqual(len(table_rows), 1 + 2 * 3 * 3 * 2 * 3)
        self.assertEqual(len(cross_rows), 1 + 3 * 3 * 2 * 3)

        # Every 0-cadence row matches the 5-option run without --compare-notification-cadence identically.
        _, wc_comb = without_cadence.stdout.split("\nBattery profile comparison", 1)
        wc_tbl, wc_cross = wc_comb.split("\n\nProfile crossover summary", 1)
        wc_tbl_rows = [line.strip().split(" | ") for line in wc_tbl.splitlines() if " | " in line][1:]
        wc_cross_rows = [line.strip().split(" | ") for line in wc_cross.splitlines() if " | " in line][1:]
        self.assertEqual(
            [[*r[:5], *r[7:]] for r in table_rows[1:] if r[5] == "0"],
            wc_tbl_rows,
        )
        self.assertEqual(
            [[*r[:3], *r[4:]] for r in cross_rows[1:] if r[3] == "0"],
            wc_cross_rows,
        )

        # Pairwise combinations verify crossover prose and headers.
        sleep_cad = run_cli(
            "--light-presses", "4", "--profile-compare",
            "--compare-sleep-ma", "0.2", "--compare-notification-cadence", "4",
            "--compare-temperature", "nominal",
        )
        self.assertEqual(sleep_cad.returncode, 0, sleep_cad.stderr)
        self.assertIn(
            "and the compared sleep currents and notification cadences plus the report's "
            "divider, self-discharge and temperature derating inputs at the compared temperature.",
            sleep_cad.stdout,
        )
        self.assertIn(
            "Baseline scenario | Sleep input (mA) | Sleep drain (mAh/day) | "
            "Notification cadence (attempts/day) | Added drain once Low/Replace (mAh/day) | "
            "Temperature | Alkaline AA x4 | NiMH AA x5",
            sleep_cad.stdout,
        )

        div_cad = run_cli(
            "--light-presses", "4", "--profile-compare",
            "--compare-divider-drain", "--compare-notification-cadence", "4",
            "--compare-temperature", "nominal",
        )
        self.assertEqual(div_cad.returncode, 0, div_cad.stderr)
        self.assertIn(
            "and the compared divider drains and notification cadences plus the report's "
            "sleep, self-discharge and temperature derating inputs at the compared temperature.",
            div_cad.stdout,
        )

        start_cad = run_cli(
            "--light-presses", "4", "--profile-compare",
            "--compare-start-charge-pct", "90", "--compare-notification-cadence", "4",
            "--compare-temperature", "nominal",
        )
        self.assertEqual(start_cad.returncode, 0, start_cad.stderr)
        self.assertIn(
            "and the compared starting charges and notification cadences plus the report's "
            "sleep, divider, self-discharge and temperature derating inputs at the compared temperature.",
            start_cad.stdout,
        )

        # Preserves --compare-s abbreviation alongside --compare-notification-cadence.
        abbrev = run_cli(
            "--profile-compare", "--compare-s=0.2",
            "--compare-notification-cadence", "4", "--compare-temperature", "nominal",
        )
        full_opt = run_cli(
            "--profile-compare", "--compare-sleep-ma", "0.2",
            "--compare-notification-cadence", "4", "--compare-temperature", "nominal",
        )
        self.assertEqual(abbrev.returncode, 0, abbrev.stderr)
        self.assertEqual(abbrev.stdout, full_opt.stdout)

        # Zero base drain stays unbounded at 100% starting charge (notifications only fire once Low),
        # while an already-Low 30% starting charge reaches Replace in finite days with nonzero cadence.
        zero_drain = run_cli(
            "--timer-wakes", "0", "--profile-compare",
            "--compare-start-charge-pct", "30",
            "--compare-notification-cadence", "4",
            "--compare-temperature", "nominal",
        )
        self.assertEqual(zero_drain.returncode, 0, zero_drain.stderr)
        _, zd_comb = zero_drain.stdout.split("\nBattery profile comparison", 1)
        zd_tbl, _ = zd_comb.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Custom scenario | 100% | 4 | 6 | Nominal (20–25 °C) | unbounded / unbounded | unbounded / unbounded",
            zd_tbl,
        )
        self.assertIn(
            "Custom scenario | 30% | 0 | 0 | Nominal (20–25 °C) | 0 / unbounded | 0 / unbounded",
            zd_tbl,
        )
        zero_scen = bl.Scenario("Custom scenario", Decimal(0), Decimal(0), Decimal(4))
        alk_30 = bl.simulate_lifecycle(self.constants.alkaline, zero_scen, self.constants, start_charge_pct=Decimal(30))
        nimh_30 = bl.simulate_lifecycle(self.constants.nimh, zero_scen, self.constants, start_charge_pct=Decimal(30))
        self.assertIn(
            f"Custom scenario | 30% | 4 | 6 | Nominal (20–25 °C) | "
            f"0 / {alk_30.days_to_replace} | 0 / {nimh_30.days_to_replace}",
            zd_tbl,
        )

        # All 10 default scenarios have mixed baseline cadences (0, 1, 4, 12) and deduplicate per scenario.
        for stated, expected_per_temp in (("24", 20), ("4", 18), ("0", 14)):
            with self.subTest(default_scenarios_cadence=stated):
                all_sc = run_cli("--profile-compare", "--compare-notification-cadence", stated)
                self.assertEqual(all_sc.returncode, 0, all_sc.stderr)
                _, all_comb = all_sc.stdout.split("\nBattery profile comparison", 1)
                all_tbl, _ = all_comb.split("\n\nProfile crossover summary", 1)
                self.assertIn(
                    f"Notification cadences compared (attempts/day once Low/Replace): "
                    f"each scenario's baseline plus {stated}/day.",
                    all_tbl,
                )
                all_rows = [line.strip().split(" | ") for line in all_tbl.splitlines() if " | " in line][1:]
                self.assertEqual(len(all_rows), expected_per_temp * 3)

        # Recomputes dynamically from parsed firmware MAH_PER_NOTIFY constant.
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, replacements = re.subn(r"(MAH_PER_NOTIFY\s*=\s*)[\d.]+f", r"\g<1>2.0f", ino)
            self.assertEqual(replacements, 1)
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            parsed = run_cli(
                "--root", tmp, "--profile-compare",
                "--compare-usage-pattern", "moderate",
                "--compare-temperature", "nominal",
                "--compare-notification-cadence", "4",
            )
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        c_mod = replace(self.constants, mah_per_notify=Decimal("2.0"))
        _, _, mod_s, _ = bl._usage_pattern_scenarios(c_mod, Decimal(0), Decimal(0))
        mod_4 = replace(mod_s, notifications_per_day=Decimal(4))
        alk_cad = bl.simulate_lifecycle(c_mod.alkaline, mod_4, c_mod)
        nimh_cad = bl.simulate_lifecycle(c_mod.nimh, mod_4, c_mod)
        self.assertIn("Each assumed notification attempt adds 2 mAh", parsed.stdout)
        self.assertIn(
            f"Moderate use (4 presses/day, notify off) | 4 | 8 | Nominal (20–25 °C) | "
            f"{alk_cad.days_to_low} / {alk_cad.days_to_replace} | "
            f"{nimh_cad.days_to_low} / {nimh_cad.days_to_replace}",
            parsed.stdout,
        )

    def test_cli_profile_compare_cadence_rejects_invalid_values(self):
        for bad in ("-1", "-0.1", "abc", "nan", "inf", "-inf", "1e12", ""):
            for flags in (("--profile-compare",), ()):
                with self.subTest(bad=bad, flags=flags):
                    out = run_cli(*flags, f"--compare-notification-cadence={bad}")
                    self.assertEqual(out.returncode, 2)
                    self.assertIn("INVALID: --compare-notification-cadence", out.stderr)
                    self.assertEqual(out.stdout, "")

        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(0), Decimal(0)), "nimh": (Decimal(0), Decimal(0))}
        for bad in (
            -1, Decimal("-0.1"), Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity"),
            bl.MAX_CLI_VALUE + 1, True, False, "abc", "", None,
        ):
            with self.subTest(direct_bad=bad):
                with self.assertRaises(ValueError):
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating, compare_notification_cadences=(bad,),
                    )

    def test_cli_profile_compare_held_button_default_and_without_flag_reproduce_existing_outputs(self):
        # Omitting or stating only 0 reproduces the default comparison output byte-identically.
        for base_args, zero_flags in (
            (("--profile-compare",),
             (("--compare-held-button-drain", "0"), ("--compare-held-button-drain", "0.0"),
              ("--compare-held-button-drain", "0", "--compare-held-button-drain", "0.0"))),
            (("--profile-compare", "--light-presses", "4"),
             (("--compare-held-button-drain", "0"), ("--compare-held-button-drain", "0.0"))),
            (("--profile-compare", "--compare-usage-pattern", "moderate"),
             (("--compare-held-button-drain", "0"),)),
            (("--profile-compare", "--compare-usage-pattern", "moderate", "--compare-usage-pattern", "heavy",
              "--compare-sleep-ma", "0.2", "--compare-divider-drain",
              "--compare-temperature", "winter", "--compare-start-charge-pct", "90",
              "--compare-notification-cadence", "4",
              "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10"),
             (("--compare-held-button-drain", "0"), ("--compare-held-button-drain", "0.0"))),
        ):
            baseline = run_cli(*base_args)
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            for held_flags in zero_flags:
                with self.subTest(base_args=base_args, held_flags=held_flags):
                    repeated = run_cli(*base_args, *held_flags)
                    self.assertEqual(repeated.returncode, 0, repeated.stderr)
                    self.assertEqual(repeated.stdout, baseline.stdout)

        # Direct helper calls with empty or zero-only compare_held_button_cycles match default calls.
        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(20), Decimal(5)), "nimh": (Decimal(10), Decimal(3))}
        for kwargs in (
            {},
            {"compare_sleep_ma": (Decimal("0.2"),)},
            {"compare_temperatures": ("winter",)},
            {"compare_usage_patterns": ("moderate",)},
            {"compare_start_charge_pcts": (Decimal(90),)},
            {"compare_divider_drain_ma": (Decimal("0.05"),)},
            {"compare_notification_cadences": (Decimal(4),)},
            {
                "compare_sleep_ma": (Decimal("0.2"),),
                "compare_temperatures": ("winter",),
                "compare_usage_patterns": ("moderate",),
                "compare_start_charge_pcts": (Decimal(90),),
                "compare_divider_drain_ma": (Decimal("0.05"),),
                "compare_notification_cadences": (Decimal(4),),
            },
        ):
            with self.subTest(kwargs=kwargs):
                default_text = bl._format_profile_comparison(
                    scenarios, self.constants, profiles, derating, **kwargs,
                )
                for zero_arg in ((), (Decimal(0),), (Decimal(0), Decimal("0.0"))):
                    self.assertEqual(
                        bl._format_profile_comparison(
                            scenarios, self.constants, profiles, derating,
                            compare_held_button_cycles=zero_arg, **kwargs,
                        ),
                        default_text,
                    )

        # Without --profile-compare, --compare-held-button-drain leaves all other outputs byte-identical.
        for base_args in (
            (),
            ("--light-presses", "4"),
            ("--sleep-ma", "0.2", "--profile", "nimh", "--weekly-rhythm"),
            ("--year-profile", "--away-month", "8", "--usage-patterns"),
            ("--sleep-ma", "0.2", "--held-button-drain"),
        ):
            baseline = run_cli(*base_args)
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            for extra in (
                ("--compare-held-button-drain", "10"),
                ("--compare-held-button-drain", "10", "--compare-held-button-drain", "60"),
            ):
                with self.subTest(without_compare=base_args, extra=extra):
                    with_held = run_cli(*base_args, *extra)
                    self.assertEqual(with_held.returncode, 0, with_held.stderr)
                    self.assertEqual(with_held.stdout, baseline.stdout)

    def test_cli_profile_compare_zero_held_button_preserves_precise_light_press_rate(self):
        args = (
            "--light-presses", "1.2345678901234567890123456002e-30", "--timer-wakes", "0",
            "--profile-compare", "--compare-temperature", "nominal",
        )
        reference = run_cli(*args, "--notifications", "4")
        self.assertEqual(reference.returncode, 0, reference.stderr)
        reference_row = next(
            line for line in reference.stdout.splitlines()
            if line.startswith("    Custom scenario | Nominal")
        )
        for held_flags, row_start in (
            ((), "    Custom scenario | 4 | 6 | Nominal"),
            (("--compare-held-button-drain", "0"), "    Custom scenario | 4 | 6 | Nominal"),
            (("--compare-held-button-drain", "10"), "    Custom scenario | 4 | 6 | 0 | 0 | Nominal"),
        ):
            with self.subTest(held_flags=held_flags):
                compared = run_cli(*args, "--compare-notification-cadence", "4", *held_flags)
                self.assertEqual(compared.returncode, 0, compared.stderr)
                compared_row = next(line for line in compared.stdout.splitlines() if line.startswith(row_start))
                self.assertEqual(compared_row.rsplit(" | ", 2)[-2:], reference_row.rsplit(" | ", 2)[-2:])

    def test_cli_profile_compare_held_button_compares_stated_drains_and_cross_checks_inputs(self):
        base_args = (
            "--profile", "alkaline", "--light-presses", "4", "--sleep-ma", "0.2",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        main_only = run_cli(*base_args)
        compared = run_cli(
            *base_args, "--profile-compare",
            "--compare-held-button-drain", "60",
            "--compare-held-button-drain", "10",
            "--compare-held-button-drain", "10.0",
            "--compare-held-button-drain", "0",
        )
        self.assertEqual(main_only.returncode, 0, main_only.stderr)
        self.assertEqual(compared.returncode, 0, compared.stderr)

        report, combined = compared.stdout.split("\nBattery profile comparison", 1)
        table, crossover = combined.split("\n\nProfile crossover summary", 1)
        self.assertEqual(report, main_only.stdout)
        self.assertNotIn("NiMH AA x5", report)
        self.assertIn(
            "Held-button drains compared (extra light-press wake cycles/day, limitation #117): "
            "0/day (baseline), 10/day, 60/day.",
            table,
        )
        self.assertIn(
            "Each assumed extra wake cycle adds 0.4 mAh from the placeholder light-press cost "
            "on top of each baseline scenario's light presses/day.",
            table,
        )
        self.assertIn(
            "Sweeps 0–100 light presses/day (step 1) with timer 4/day, notify 0/day on Low/Replace, lock 0/day, "
            "and the compared held-button drains plus the report's "
            "sleep, divider, self-discharge and temperature derating inputs.",
            crossover,
        )
        self.assertIn(
            "Each row adds the stated extra held-button wake cycles/day on top of the swept light presses/day.",
            crossover,
        )
        lower = combined.lower()
        for word in ("recommend", "prefer", "choose", "better", "best", "should"):
            self.assertNotIn(word, lower)

        got_table_rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line]
        got_cross_rows = [line.strip().split(" | ") for line in crossover.splitlines() if " | " in line]
        self.assertEqual(
            got_table_rows[0],
            ["Baseline scenario", "Extra light-press wake cycles/day", "Extra drain (mAh/day)",
             "Temperature", "Alkaline AA x4", "NiMH AA x5"],
        )
        self.assertEqual(
            got_cross_rows[0],
            [
                "Extra light-press wake cycles/day", "Temperature",
                "Alkaline AA x4 longer (presses/day)", "NiMH AA x5 longer (presses/day)",
                "Equal (presses/day)", "Crossover (presses/day)",
            ],
        )
        self.assertEqual(len(got_table_rows), 1 + 3 * 3)
        self.assertEqual(len(got_cross_rows), 1 + 3 * 3)
        self.assertEqual(
            [(row[1], row[2]) for row in got_table_rows[1::3]],
            [("0", "0"), ("10", "4"), ("60", "24")],
        )

        # Cross-check every compared held-button drain row against standalone --light-presses (4 + extra).
        for index, extra in enumerate((0, 10, 60)):
            standalone_args = (
                "--profile", "alkaline", "--light-presses", str(4 + extra), "--sleep-ma", "0.2",
                "--alkaline-self-discharge-pct-per-month", "0.25",
                "--nimh-self-discharge-pct-per-month", "1.25",
                "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
                "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
                "--profile-compare",
            )
            standalone = run_cli(*standalone_args)
            self.assertEqual(standalone.returncode, 0, standalone.stderr)
            _, st_combined = standalone.stdout.split("\nBattery profile comparison", 1)
            st_table, st_cross = st_combined.split("\n\nProfile crossover summary", 1)
            st_table_rows = [line.strip().split(" | ") for line in st_table.splitlines() if " | " in line][1:]
            slice_table = got_table_rows[1 + 3 * index:1 + 3 * (index + 1)]
            for got, expected in zip(slice_table, st_table_rows):
                self.assertEqual([got[0], got[3], got[4], got[5]], expected)
            if extra == 0:
                st_cross_rows = [line.strip().split(" | ") for line in st_cross.splitlines() if " | " in line][1:]
                for got, expected in zip(got_cross_rows[1:4], st_cross_rows):
                    self.assertEqual(got[1:], expected)

        # Verify crossover shifts by the exact extra wake cycle count at Winter (0 C).
        shifted = run_cli(
            *base_args, "--profile-compare",
            "--compare-temperature", "winter",
            "--compare-held-button-drain", "5",
            "--compare-held-button-drain", "10",
        )
        self.assertEqual(shifted.returncode, 0, shifted.stderr)
        _, sh_cross = shifted.stdout.split("\n\nProfile crossover summary", 1)
        sh_cross_rows = [line.strip().split(" | ") for line in sh_cross.splitlines() if " | " in line][1:]
        self.assertEqual(sh_cross_rows, [
            ["0", "Winter (0 °C)", "0–5", "10–100", "6–9", "10 (equal at 6–9)"],
            ["5", "Winter (0 °C)", "0", "5–100", "1–4", "5 (equal at 1–4)"],
            ["10", "Winter (0 °C)", "none", "0–100", "none", "none"],
        ])

        # Cross-check built-in moderate usage + #284 inputs (0, 10, 60) against --held-button-drain.
        held_284 = run_cli("--held-button-drain")
        cmp_284 = run_cli(
            "--profile-compare", "--compare-usage-pattern", "moderate",
            "--compare-temperature", "nominal",
            "--compare-held-button-drain", "10",
            "--compare-held-button-drain", "60",
        )
        self.assertEqual(held_284.returncode, 0, held_284.stderr)
        self.assertEqual(cmp_284.returncode, 0, cmp_284.stderr)
        _, table_284 = held_284.stdout.split("\nHeld-button drain", 1)
        rows_284 = [line.strip().split(" | ") for line in table_284.splitlines() if " | " in line][1:]
        _, cmp_284_body = cmp_284.stdout.split("\nBattery profile comparison", 1)
        cmp_284_tbl, _ = cmp_284_body.split("\n\nProfile crossover summary", 1)
        cmp_284_rows = [line.strip().split(" | ") for line in cmp_284_tbl.splitlines() if " | " in line][1:]
        self.assertEqual(len(cmp_284_rows), len(rows_284))
        for got, ref in zip(cmp_284_rows, rows_284):
            self.assertEqual(got[1], ref[0])
            self.assertEqual(got[2], ref[1])
            self.assertEqual(got[4], ref[2])
            self.assertEqual(got[5], ref[3])

    def test_cli_profile_compare_held_button_combines_with_all_compare_options_unbounded_and_parsed_costs(self):
        # Exact docs/POWER_BUDGET.md example combining all seven --compare-* options.
        base_args = (
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        six_flags = (
            "--profile-compare",
            "--compare-usage-pattern", "moderate", "--compare-usage-pattern", "heavy",
            "--compare-sleep-ma", "0.2", "--compare-sleep-ma", "0.5",
            "--compare-divider-drain", "--compare-divider-drain-ma", "0.05",
            "--compare-temperature", "winter",
            "--compare-start-charge-pct", "90",
            "--compare-notification-cadence", "1", "--compare-notification-cadence", "4",
        )
        without_held = run_cli(*base_args, *six_flags)
        combined_cmp = run_cli(
            *base_args, *six_flags,
            "--compare-held-button-drain", "10",
            "--compare-held-button-drain", "60",
        )
        self.assertEqual(without_held.returncode, 0, without_held.stderr)
        self.assertEqual(combined_cmp.returncode, 0, combined_cmp.stderr)

        _, comb = combined_cmp.stdout.split("\nBattery profile comparison", 1)
        table, crossover = comb.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Baseline usage patterns compared: Moderate use (4 presses/day, notify off), "
            "Heavy use (10 presses/day, notify off).",
            table,
        )
        self.assertIn(
            "Held-button drains compared (extra light-press wake cycles/day, limitation #117): "
            "0/day (baseline), 10/day, 60/day.",
            table,
        )
        self.assertIn("Temperature compared: Winter (0 °C).", table)
        self.assertIn(
            "Sweeps 0–100 light presses/day (step 1) with timer 4/day, lock 0/day, "
            "and the compared sleep currents, divider drains, starting charges, notification cadences "
            "and held-button drains plus the report's self-discharge and temperature derating inputs "
            "at the compared temperature.",
            crossover,
        )

        table_rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line]
        cross_rows = [line.strip().split(" | ") for line in crossover.splitlines() if " | " in line]
        self.assertEqual(table_rows[0], [
            "Baseline scenario", "Board sleep input (mA)", "Divider drain (mA)",
            "Total standing drain incl. divider (mAh/day)", "Starting charge (%)",
            "Notification cadence (attempts/day)", "Added drain once Low/Replace (mAh/day)",
            "Extra light-press wake cycles/day", "Extra drain (mAh/day)",
            "Temperature", "Alkaline AA x4", "NiMH AA x5",
        ])
        self.assertEqual(cross_rows[0], [
            "Board sleep input (mA)", "Divider drain (mA)", "Starting charge (%)",
            "Notification cadence (attempts/day)", "Extra light-press wake cycles/day",
            "Temperature",
            "Alkaline AA x4 longer (presses/day)", "NiMH AA x5 longer (presses/day)",
            "Equal (presses/day)", "Crossover (presses/day)",
        ])
        self.assertEqual(len(table_rows), 1 + 2 * 3 * 3 * 2 * 3 * 3)
        self.assertEqual(len(cross_rows), 1 + 3 * 3 * 2 * 3 * 3)

        # Every 0-extra-cycle row matches the 6-option run without --compare-held-button-drain identically.
        _, wh_comb = without_held.stdout.split("\nBattery profile comparison", 1)
        wh_tbl, wh_cross = wh_comb.split("\n\nProfile crossover summary", 1)
        wh_tbl_rows = [line.strip().split(" | ") for line in wh_tbl.splitlines() if " | " in line][1:]
        wh_cross_rows = [line.strip().split(" | ") for line in wh_cross.splitlines() if " | " in line][1:]
        self.assertEqual(
            [[*r[:7], *r[9:]] for r in table_rows[1:] if r[7] == "0"],
            wh_tbl_rows,
        )
        self.assertEqual(
            [[*r[:4], *r[5:]] for r in cross_rows[1:] if r[4] == "0"],
            wh_cross_rows,
        )

        # Pairwise combinations verify crossover prose and headers.
        sleep_held = run_cli(
            "--light-presses", "4", "--profile-compare",
            "--compare-sleep-ma", "0.2", "--compare-held-button-drain", "10",
            "--compare-temperature", "nominal",
        )
        self.assertEqual(sleep_held.returncode, 0, sleep_held.stderr)
        self.assertIn(
            "and the compared sleep currents and held-button drains plus the report's "
            "divider, self-discharge and temperature derating inputs at the compared temperature.",
            sleep_held.stdout,
        )
        self.assertIn(
            "Baseline scenario | Sleep input (mA) | Sleep drain (mAh/day) | "
            "Extra light-press wake cycles/day | Extra drain (mAh/day) | "
            "Temperature | Alkaline AA x4 | NiMH AA x5",
            sleep_held.stdout,
        )

        div_held = run_cli(
            "--light-presses", "4", "--profile-compare",
            "--compare-divider-drain", "--compare-held-button-drain", "10",
            "--compare-temperature", "nominal",
        )
        self.assertEqual(div_held.returncode, 0, div_held.stderr)
        self.assertIn(
            "and the compared divider drains and held-button drains plus the report's "
            "sleep, self-discharge and temperature derating inputs at the compared temperature.",
            div_held.stdout,
        )

        start_held = run_cli(
            "--light-presses", "4", "--profile-compare",
            "--compare-start-charge-pct", "90", "--compare-held-button-drain", "10",
            "--compare-temperature", "nominal",
        )
        self.assertEqual(start_held.returncode, 0, start_held.stderr)
        self.assertIn(
            "and the compared starting charges and held-button drains plus the report's "
            "sleep, divider, self-discharge and temperature derating inputs at the compared temperature.",
            start_held.stdout,
        )

        cad_held = run_cli(
            "--light-presses", "4", "--profile-compare",
            "--compare-notification-cadence", "4", "--compare-held-button-drain", "10",
            "--compare-temperature", "nominal",
        )
        self.assertEqual(cad_held.returncode, 0, cad_held.stderr)
        self.assertIn(
            "and the compared notification cadences and held-button drains plus the report's "
            "sleep, divider, self-discharge and temperature derating inputs at the compared temperature.",
            cad_held.stdout,
        )

        # Preserves --compare-s abbreviation alongside --compare-held-button-drain.
        abbrev = run_cli(
            "--profile-compare", "--compare-s=0.2",
            "--compare-held-button-drain", "10", "--compare-temperature", "nominal",
        )
        full_opt = run_cli(
            "--profile-compare", "--compare-sleep-ma", "0.2",
            "--compare-held-button-drain", "10", "--compare-temperature", "nominal",
        )
        self.assertEqual(abbrev.returncode, 0, abbrev.stderr)
        self.assertEqual(abbrev.stdout, full_opt.stdout)

        # Zero base drain stays unbounded at 0 extra cycles and becomes finite at 10 extra cycles.
        zero_drain = run_cli(
            "--timer-wakes", "0", "--profile-compare",
            "--compare-held-button-drain", "10",
            "--compare-temperature", "nominal",
        )
        self.assertEqual(zero_drain.returncode, 0, zero_drain.stderr)
        _, zd_comb = zero_drain.stdout.split("\nBattery profile comparison", 1)
        zd_tbl, zd_cross = zd_comb.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Custom scenario | 0 | 0 | Nominal (20–25 °C) | unbounded / unbounded | unbounded / unbounded",
            zd_tbl,
        )
        zero_scen = bl.Scenario("Custom scenario", Decimal(10), Decimal(0), Decimal(0))
        alk_10 = bl.simulate_lifecycle(self.constants.alkaline, zero_scen, self.constants)
        nimh_10 = bl.simulate_lifecycle(self.constants.nimh, zero_scen, self.constants)
        self.assertIn(
            f"Custom scenario | 10 | 4 | Nominal (20–25 °C) | "
            f"{alk_10.days_to_low} / {alk_10.days_to_replace} | "
            f"{nimh_10.days_to_low} / {nimh_10.days_to_replace}",
            zd_tbl,
        )
        zd_cross_rows = [line.strip().split(" | ") for line in zd_cross.splitlines() if " | " in line][1:]
        self.assertEqual(zd_cross_rows, [
            ["0", "Nominal (20–25 °C)", "1–100", "none", "0", "none"],
            ["10", "Nominal (20–25 °C)", "0–100", "none", "none", "none"],
        ])

        # All 10 default scenarios each get 0, 10 and 60 extra cycles across all 3 temperatures.
        all_sc = run_cli(
            "--profile-compare",
            "--compare-held-button-drain", "10",
            "--compare-held-button-drain", "60",
        )
        self.assertEqual(all_sc.returncode, 0, all_sc.stderr)
        _, all_comb = all_sc.stdout.split("\nBattery profile comparison", 1)
        all_tbl, _ = all_comb.split("\n\nProfile crossover summary", 1)
        all_rows = [line.strip().split(" | ") for line in all_tbl.splitlines() if " | " in line][1:]
        self.assertEqual(len(all_rows), 10 * 3 * 3)

        # Recomputes dynamically from parsed firmware MAH_PER_LIGHT_PUSH constant.
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, replacements = re.subn(r"(MAH_PER_LIGHT_PUSH\s*=\s*)[\d.]+f", r"\g<1>2.0f", ino)
            self.assertEqual(replacements, 1)
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            parsed = run_cli(
                "--root", tmp, "--profile-compare",
                "--compare-usage-pattern", "moderate",
                "--compare-temperature", "nominal",
                "--compare-held-button-drain", "10",
            )
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        c_mod = replace(self.constants, mah_per_light_push=Decimal("2.0"))
        _, _, mod_s, _ = bl._usage_pattern_scenarios(c_mod, Decimal(0), Decimal(0))
        mod_14 = replace(mod_s, light_presses_per_day=mod_s.light_presses_per_day + Decimal(10))
        alk_held = bl.simulate_lifecycle(c_mod.alkaline, mod_14, c_mod)
        nimh_held = bl.simulate_lifecycle(c_mod.nimh, mod_14, c_mod)
        self.assertIn("Each assumed extra wake cycle adds 2 mAh", parsed.stdout)
        self.assertIn(
            f"Moderate use (4 presses/day, notify off) | 10 | 20 | Nominal (20–25 °C) | "
            f"{alk_held.days_to_low} / {alk_held.days_to_replace} | "
            f"{nimh_held.days_to_low} / {nimh_held.days_to_replace}",
            parsed.stdout,
        )

    def test_cli_profile_compare_held_button_rejects_invalid_values(self):
        for bad in ("-1", "-0.1", "abc", "nan", "inf", "-inf", "1e12", ""):
            for flags in (("--profile-compare",), ()):
                with self.subTest(bad=bad, flags=flags):
                    out = run_cli(*flags, f"--compare-held-button-drain={bad}")
                    self.assertEqual(out.returncode, 2)
                    self.assertIn("INVALID: --compare-held-button-drain", out.stderr)
                    self.assertEqual(out.stdout, "")

        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(0), Decimal(0)), "nimh": (Decimal(0), Decimal(0))}
        for bad in (
            -1, Decimal("-0.1"), Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity"),
            bl.MAX_CLI_VALUE + 1, True, False, "abc", "", None,
        ):
            with self.subTest(direct_bad=bad):
                with self.assertRaises(ValueError):
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating, compare_held_button_cycles=(bad,),
                    )

    def test_cli_profile_compare_storage_preserves_start_charge_and_sleep_abbreviations(self):
        args = (
            "--profile-compare", "--compare-temperature", "winter",
            "--compare-usage-pattern", "moderate", "--compare-storage-months", "6",
        )
        full = run_cli(*args, "--compare-sleep-ma", "0.2", "--compare-start-charge-pct", "90")
        abbreviated = run_cli(*args, "--compare-s=0.2", "--compare-st=90")
        self.assertEqual(full.returncode, 0, full.stderr)
        self.assertEqual(abbreviated.returncode, 0, abbreviated.stderr)
        self.assertEqual(abbreviated.stdout, full.stdout)
        self.assertEqual(abbreviated.stderr, full.stderr)

    def test_cli_profile_compare_storage_default_and_without_flag_reproduce_existing_outputs(self):
        # Omitting or stating only 0 reproduces the default comparison output byte-identically.
        for base_args, zero_flags in (
            (("--profile-compare",),
             (("--compare-storage-months", "0"), ("--compare-storage-months", "0.0"),
              ("--compare-storage-months", "0", "--compare-storage-months", "0.0"))),
            (("--profile-compare", "--light-presses", "4", "--divider-drain"),
             (("--compare-storage-months", "0"), ("--compare-storage-months", "0.0"))),
            (("--profile-compare", "--compare-usage-pattern", "moderate",
              "--alkaline-self-discharge-pct-per-month", "0.25",
              "--nimh-self-discharge-pct-per-month", "1.25"),
             (("--compare-storage-months", "0"),)),
            (("--profile-compare", "--compare-usage-pattern", "moderate", "--compare-usage-pattern", "heavy",
              "--compare-sleep-ma", "0.2", "--compare-divider-drain",
              "--compare-temperature", "winter", "--compare-start-charge-pct", "90",
              "--compare-notification-cadence", "4", "--compare-held-button-drain", "10",
              "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10"),
             (("--compare-storage-months", "0"), ("--compare-storage-months", "0.0"))),
            (("--profile-compare", "--light-presses", "4", "--storage-months", "6"),
             (("--compare-storage-months", "0"),)),
        ):
            baseline = run_cli(*base_args)
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            for storage_flags in zero_flags:
                with self.subTest(base_args=base_args, storage_flags=storage_flags):
                    repeated = run_cli(*base_args, *storage_flags)
                    self.assertEqual(repeated.returncode, 0, repeated.stderr)
                    self.assertEqual(repeated.stdout, baseline.stdout)

        # Direct helper calls with empty or zero-only compare_storage_months match default calls.
        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(20), Decimal(5)), "nimh": (Decimal(10), Decimal(3))}
        for kwargs in (
            {},
            {"compare_sleep_ma": (Decimal("0.2"),)},
            {"compare_temperatures": ("winter",)},
            {"compare_usage_patterns": ("moderate",)},
            {"compare_start_charge_pcts": (Decimal(90),)},
            {"compare_divider_drain_ma": (Decimal("0.05"),)},
            {"compare_notification_cadences": (Decimal(4),)},
            {"compare_held_button_cycles": (Decimal(10),)},
            {
                "compare_sleep_ma": (Decimal("0.2"),),
                "compare_temperatures": ("winter",),
                "compare_usage_patterns": ("moderate",),
                "compare_start_charge_pcts": (Decimal(90),),
                "compare_divider_drain_ma": (Decimal("0.05"),),
                "compare_notification_cadences": (Decimal(4),),
                "compare_held_button_cycles": (Decimal(10),),
            },
        ):
            with self.subTest(kwargs=kwargs):
                default_text = bl._format_profile_comparison(
                    scenarios, self.constants, profiles, derating, **kwargs,
                )
                for zero_arg in ((), (Decimal(0),), (Decimal(0), Decimal("0.0"))):
                    self.assertEqual(
                        bl._format_profile_comparison(
                            scenarios, self.constants, profiles, derating,
                            compare_storage_months=zero_arg, **kwargs,
                        ),
                        default_text,
                    )

        # Without --profile-compare, --compare-storage-months leaves all other outputs byte-identical.
        for base_args in (
            (),
            ("--light-presses", "4"),
            ("--sleep-ma", "0.2", "--profile", "nimh", "--weekly-rhythm"),
            ("--year-profile", "--away-month", "8", "--usage-patterns"),
            ("--sleep-ma", "0.2", "--storage-months", "6"),
        ):
            baseline = run_cli(*base_args)
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            for extra in (
                ("--compare-storage-months", "6"),
                ("--compare-storage-months", "3", "--compare-storage-months", "12"),
            ):
                with self.subTest(without_compare=base_args, extra=extra):
                    with_storage = run_cli(*base_args, *extra)
                    self.assertEqual(with_storage.returncode, 0, with_storage.stderr)
                    self.assertEqual(with_storage.stdout, baseline.stdout)

    def test_cli_profile_compare_storage_compares_stated_periods_and_cross_checks_inputs(self):
        base_args = (
            "--profile", "alkaline", "--light-presses", "4", "--sleep-ma", "0.2",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        main_only = run_cli(*base_args)
        full_cmp = run_cli(*base_args, "--profile-compare")
        storage_335 = run_cli(
            *base_args,
            "--storage-months", "0", "--storage-months", "3",
            "--storage-months", "6", "--storage-months", "12",
        )
        compared = run_cli(
            *base_args, "--profile-compare",
            "--compare-storage-months", "12",
            "--compare-storage-months", "6.0",
            "--compare-storage-months", "6",
            "--compare-storage-months", "3",
            "--compare-storage-months", "0",
        )
        for res in (main_only, full_cmp, storage_335, compared):
            self.assertEqual(res.returncode, 0, res.stderr)

        report, combined = compared.stdout.split("\nBattery profile comparison", 1)
        table, crossover = combined.split("\n\nProfile crossover summary", 1)
        self.assertEqual(report, main_only.stdout)
        self.assertNotIn("NiMH AA x5", report)
        self.assertIn(
            "Storage periods compared: 0 months (baseline), 3 months, 6 months, 12 months.",
            table,
        )
        self.assertIn(
            "Storage uses only each profile's self-discharge and divider standing drain "
            "(0.0272727 mA) over 30-day months, starting from full nominal capacity.",
            table,
        )
        self.assertIn(
            "Post-storage starting charge offsets counted consumption at installation; "
            "Day 0 means the estimator reports that level or a more severe level at installation.",
            table,
        )
        self.assertIn(
            "Post-storage starting charge from 100% (Alkaline AA x4 / NiMH AA x5): "
            "0 months 100.00% / 100.00%, 3 months 96.30% / 93.15%, "
            "6 months 92.61% / 86.30%, 12 months 85.22% / 72.60%.",
            table,
        )
        self.assertIn(
            "Sweeps 0–100 light presses/day (step 1) with timer 4/day, notify 0/day on Low/Replace, lock 0/day, "
            "and the compared storage periods plus the report's "
            "sleep, divider, self-discharge and temperature derating inputs.",
            crossover,
        )
        self.assertIn(
            "Each row starts each profile from its post-storage charge "
            "(from each profile's self-discharge and 0.0272727 mA storage divider drain).",
            crossover,
        )
        lower = combined.lower()
        for word in ("recommend", "prefer", "choose", "better", "best", "should"):
            self.assertNotIn(word, lower)

        # 0-month rows match default --profile-compare identically in both table and crossover.
        _, full_combined = full_cmp.stdout.split("\nBattery profile comparison", 1)
        full_table, full_cross = full_combined.split("\n\nProfile crossover summary", 1)
        full_table_rows = [line.strip().split(" | ") for line in full_table.splitlines() if " | " in line][1:]
        full_cross_rows = [line.strip().split(" | ") for line in full_cross.splitlines() if " | " in line][1:]
        got_table_rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line]
        got_cross_rows = [line.strip().split(" | ") for line in crossover.splitlines() if " | " in line]
        self.assertEqual(
            got_table_rows[0],
            ["Scenario", "Storage months", "Temperature", "Alkaline AA x4", "NiMH AA x5"],
        )
        self.assertEqual(
            got_cross_rows[0],
            [
                "Storage months", "Temperature",
                "Alkaline AA x4 longer (presses/day)", "NiMH AA x5 longer (presses/day)",
                "Equal (presses/day)", "Crossover (presses/day)",
            ],
        )
        self.assertEqual(len(got_table_rows), 1 + 4 * 3)
        self.assertEqual(len(got_cross_rows), 1 + 4 * 3)
        self.assertEqual(
            [[row[0], row[2], row[3], row[4]] for row in got_table_rows[1:4]],
            full_table_rows,
        )
        self.assertEqual(
            [row[1:] for row in got_cross_rows[1:4]],
            full_cross_rows,
        )

        # Cross-check post-storage percentages against #335 --storage-months and lifecycle results
        # against direct simulate_lifecycle(..., start_charge_pct=storage_pct) across all temperatures.
        _, s335_table = storage_335.stdout.split("\nStorage period", 1)
        s335_pcts = {}
        for line in s335_table.splitlines():
            if "% |" in line:
                m_str, alk_p, nimh_p = [part.strip() for part in line.split(" | ")]
                s335_pcts[m_str] = (alk_p, nimh_p)
        alk_sd = replace(self.constants.alkaline, self_discharge_pct_per_month=Decimal("0.25"))
        nimh_sd = replace(self.constants.nimh, self_discharge_pct_per_month=Decimal("1.25"))
        scen = bl.Scenario("Custom scenario", Decimal(4), self.constants.default_timer_wakes_per_day,
                           Decimal(0), sleep_ma=Decimal("0.2"))
        div_ma = bl.divider_standing_drain_ma()
        derating_pairs = ((Decimal(0), Decimal(0)), (Decimal(20), Decimal(10)), (Decimal(5), Decimal(3)))
        for idx, months in enumerate((Decimal(0), Decimal(3), Decimal(6), Decimal(12))):
            alk_pct = bl._effective_start_charge_pct(alk_sd, Decimal(100), months, div_ma)
            nimh_pct = bl._effective_start_charge_pct(nimh_sd, Decimal(100), months, div_ma)
            self.assertEqual((f"{alk_pct:.2f}%", f"{nimh_pct:.2f}%"), s335_pcts[str(months)])
            for t_idx, (alk_der, nimh_der) in enumerate(derating_pairs):
                row = got_table_rows[1 + 3 * idx + t_idx]
                self.assertEqual(row[1], str(months))
                ra = bl.simulate_lifecycle(alk_sd, scen, self.constants,
                                           temperature_derating_pct=alk_der, start_charge_pct=alk_pct)
                rn = bl.simulate_lifecycle(nimh_sd, scen, self.constants,
                                           temperature_derating_pct=nimh_der, start_charge_pct=nimh_pct)
                self.assertEqual(row[3], f"{ra.days_to_low} / {ra.days_to_replace}")
                self.assertEqual(row[4], f"{rn.days_to_low} / {rn.days_to_replace}")

        # Winter crossover shifts as NiMH loses more charge in storage than Alkaline.
        winter_cross = [row for row in got_cross_rows[1:] if row[1] == "Winter (0 °C)"]
        self.assertEqual(winter_cross[0], ["0", "Winter (0 °C)", "0–5", "10–100", "6–9", "10 (equal at 6–9)"])
        self.assertEqual(winter_cross[1][0], "3")
        self.assertEqual(winter_cross[1][5], "46 (equal at 38–45)")
        self.assertEqual(winter_cross[2], ["6", "Winter (0 °C)", "0–99", "none", "100", "none"])
        self.assertEqual(winter_cross[3], ["12", "Winter (0 °C)", "0–100", "none", "none", "none"])

        # Reuses #335 storage divider inputs: resistor pair, --divider-drain-ma override, and 0 (disconnected).
        resistor_cmp = run_cli(
            "--light-presses", "4", "--divider-top-ohm", "110000", "--divider-bottom-ohm", "90000",
            "--profile-compare", "--compare-temperature", "nominal",
            "--compare-storage-months", "0.5", "--compare-storage-months", "100",
        )
        self.assertEqual(resistor_cmp.returncode, 0, resistor_cmp.stderr)
        _, res_comb = resistor_cmp.stdout.split("\nBattery profile comparison", 1)
        res_tbl, res_cross = res_comb.split("\n\nProfile crossover summary", 1)
        self.assertIn("divider standing drain (0.03 mA)", res_tbl)
        self.assertIn("0.5 months 99.46% / 99.43%, 100 months 0.00% / 0.00%", res_tbl)
        self.assertIn("Custom scenario | 100 | Nominal (20–25 °C) | 0 / 0 | 0 / 0", res_tbl)
        self.assertIn("100 | Nominal (20–25 °C) | none | none | 0–100 | none", res_cross)

        for div_override, expected_pcts in (
            ("0.05", "1 month 98.20% / 98.11%"),
            ("0", "1 month 100.00% / 100.00%"),
        ):
            with self.subTest(div_override=div_override):
                ov = run_cli(
                    "--light-presses", "4", "--divider-drain", "--divider-drain-ma", div_override,
                    "--profile-compare", "--compare-temperature", "nominal",
                    "--compare-storage-months", "1",
                )
                self.assertEqual(ov.returncode, 0, ov.stderr)
                _, ov_comb = ov.stdout.split("\nBattery profile comparison", 1)
                self.assertIn(f"divider standing drain ({div_override} mA)", ov_comb)
                self.assertIn(expected_pcts, ov_comb)

        # Disconnected divider (0 mA) with self-discharge still drains by self-discharge alone.
        sd_only = run_cli(
            "--light-presses", "4", "--divider-drain-ma", "0",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--profile-compare", "--compare-temperature", "nominal",
            "--compare-storage-months", "12",
        )
        self.assertEqual(sd_only.returncode, 0, sd_only.stderr)
        self.assertIn("12 months 97.00% / 85.00%", sd_only.stdout)

        # Composes independently with --storage-months without altering either section.
        both = run_cli(
            *base_args, "--profile-compare", "--compare-storage-months", "6",
            "--storage-months", "3",
        )
        self.assertEqual(both.returncode, 0, both.stderr)
        self.assertIn("Storage periods compared: 0 months (baseline), 6 months.", both.stdout)
        self.assertIn("\nStorage period (starting percentages at installation", both.stdout)
        self.assertIn("    3 | 96.30% | 93.15%", both.stdout)

    def test_cli_profile_compare_storage_combines_with_all_compare_options_unbounded_and_parsed_costs(self):
        # Exact docs/POWER_BUDGET.md example combining all eight --compare-* options.
        base_args = (
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        seven_flags = (
            "--profile-compare",
            "--compare-usage-pattern", "moderate", "--compare-usage-pattern", "heavy",
            "--compare-sleep-ma", "0.2", "--compare-sleep-ma", "0.5",
            "--compare-divider-drain", "--compare-divider-drain-ma", "0.05",
            "--compare-temperature", "winter",
            "--compare-start-charge-pct", "90",
            "--compare-notification-cadence", "1", "--compare-notification-cadence", "4",
            "--compare-held-button-drain", "10", "--compare-held-button-drain", "60",
        )
        without_storage = run_cli(*base_args, *seven_flags)
        combined_cmp = run_cli(*base_args, *seven_flags, "--compare-storage-months", "6")
        self.assertEqual(without_storage.returncode, 0, without_storage.stderr)
        self.assertEqual(combined_cmp.returncode, 0, combined_cmp.stderr)

        _, comb = combined_cmp.stdout.split("\nBattery profile comparison", 1)
        table, crossover = comb.split("\n\nProfile crossover summary", 1)
        self.assertIn("Storage periods compared: 0 months (baseline), 6 months.", table)
        self.assertIn(
            "with compared starting charges, storage loss adds to each stated starting-charge offset "
            "before installation.",
            table,
        )
        self.assertIn(
            "Sweeps 0–100 light presses/day (step 1) with timer 4/day, lock 0/day, "
            "and the compared sleep currents, divider drains, starting charges, notification cadences, "
            "held-button drains and storage periods plus the report's self-discharge and temperature derating inputs "
            "at the compared temperature.",
            crossover,
        )
        self.assertIn(
            "Each row adds the stated storage period's loss (from each profile's self-discharge "
            "and 0.0272727 mA storage divider drain) to the stated starting-charge offset before installation.",
            crossover,
        )

        table_rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line]
        cross_rows = [line.strip().split(" | ") for line in crossover.splitlines() if " | " in line]
        self.assertEqual(table_rows[0], [
            "Baseline scenario", "Board sleep input (mA)", "Divider drain (mA)",
            "Total standing drain incl. divider (mAh/day)", "Starting charge (%)",
            "Notification cadence (attempts/day)", "Added drain once Low/Replace (mAh/day)",
            "Extra light-press wake cycles/day", "Extra drain (mAh/day)",
            "Storage months", "Temperature", "Alkaline AA x4", "NiMH AA x5",
        ])
        self.assertEqual(cross_rows[0], [
            "Board sleep input (mA)", "Divider drain (mA)", "Starting charge (%)",
            "Notification cadence (attempts/day)", "Extra light-press wake cycles/day",
            "Storage months", "Temperature",
            "Alkaline AA x4 longer (presses/day)", "NiMH AA x5 longer (presses/day)",
            "Equal (presses/day)", "Crossover (presses/day)",
        ])
        self.assertEqual(len(table_rows), 1 + 2 * 3 * 3 * 2 * 3 * 3 * 2)
        self.assertEqual(len(cross_rows), 1 + 3 * 3 * 2 * 3 * 3 * 2)

        # Every 0-month row matches the 7-option run without --compare-storage-months identically.
        _, ws_comb = without_storage.stdout.split("\nBattery profile comparison", 1)
        ws_tbl, ws_cross = ws_comb.split("\n\nProfile crossover summary", 1)
        ws_tbl_rows = [line.strip().split(" | ") for line in ws_tbl.splitlines() if " | " in line][1:]
        ws_cross_rows = [line.strip().split(" | ") for line in ws_cross.splitlines() if " | " in line][1:]
        self.assertEqual(
            [[*r[:9], *r[10:]] for r in table_rows[1:] if r[9] == "0"],
            ws_tbl_rows,
        )
        self.assertEqual(
            [[*r[:5], *r[6:]] for r in cross_rows[1:] if r[5] == "0"],
            ws_cross_rows,
        )

        # Verify combining --compare-start-charge-pct 90 with --compare-storage-months 6 adds storage loss
        # onto the 90% starting-charge offset for both profiles.
        alk_sd = replace(self.constants.alkaline, self_discharge_pct_per_month=Decimal("0.25"))
        nimh_sd = replace(self.constants.nimh, self_discharge_pct_per_month=Decimal("1.25"))
        _, _, mod_s, _ = bl._usage_pattern_scenarios(self.constants, Decimal(0), Decimal(0))
        div_ma = bl.divider_standing_drain_ma()
        alk_90_6 = bl.simulate_lifecycle(
            alk_sd, mod_s, self.constants, temperature_derating_pct=Decimal(20),
            start_charge_pct=bl._effective_start_charge_pct(alk_sd, Decimal(90), Decimal(6), div_ma),
        )
        nimh_90_6 = bl.simulate_lifecycle(
            nimh_sd, mod_s, self.constants, temperature_derating_pct=Decimal(10),
            start_charge_pct=bl._effective_start_charge_pct(nimh_sd, Decimal(90), Decimal(6), div_ma),
        )
        row_90_6 = next(
            r for r in table_rows[1:]
            if r[:10] == ["Moderate use (4 presses/day, notify off)", "0", "0", "0", "90%", "0", "0", "0", "0", "6"]
        )
        self.assertEqual(row_90_6[11], f"{alk_90_6.days_to_low} / {alk_90_6.days_to_replace}")
        self.assertEqual(row_90_6[12], f"{nimh_90_6.days_to_low} / {nimh_90_6.days_to_replace}")

        # Pairwise combinations verify crossover prose and headers.
        for extra_flags, expected_prose in (
            (("--compare-sleep-ma", "0.2"),
             "and the compared sleep currents and storage periods plus the report's "
             "divider, self-discharge and temperature derating inputs at the compared temperature."),
            (("--compare-divider-drain",),
             "and the compared divider drains and storage periods plus the report's "
             "sleep, self-discharge and temperature derating inputs at the compared temperature."),
            (("--compare-start-charge-pct", "90"),
             "and the compared starting charges and storage periods plus the report's "
             "sleep, divider, self-discharge and temperature derating inputs at the compared temperature."),
            (("--compare-notification-cadence", "4"),
             "and the compared notification cadences and storage periods plus the report's "
             "sleep, divider, self-discharge and temperature derating inputs at the compared temperature."),
            (("--compare-held-button-drain", "10"),
             "and the compared held-button drains and storage periods plus the report's "
             "sleep, divider, self-discharge and temperature derating inputs at the compared temperature."),
        ):
            with self.subTest(extra_flags=extra_flags):
                pair = run_cli(
                    "--light-presses", "4", "--profile-compare",
                    "--compare-temperature", "nominal",
                    "--compare-storage-months", "6",
                    *extra_flags,
                )
                self.assertEqual(pair.returncode, 0, pair.stderr)
                self.assertIn(expected_prose, pair.stdout)

        # Zero-drain unbounded behavior across 0 months, already-Low storage, and depleted storage.
        zero_drain = run_cli(
            "--timer-wakes", "0", "--profile-compare",
            "--compare-temperature", "nominal",
            "--compare-storage-months", "65",
            "--compare-storage-months", "100",
        )
        self.assertEqual(zero_drain.returncode, 0, zero_drain.stderr)
        _, zd_comb = zero_drain.stdout.split("\nBattery profile comparison", 1)
        zd_tbl, zd_cross = zd_comb.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Custom scenario | 0 | Nominal (20–25 °C) | unbounded / unbounded | unbounded / unbounded",
            zd_tbl,
        )
        self.assertIn(
            "Custom scenario | 65 | Nominal (20–25 °C) | 0 / unbounded | 0 / unbounded",
            zd_tbl,
        )
        self.assertIn(
            "Custom scenario | 100 | Nominal (20–25 °C) | 0 / 0 | 0 / 0",
            zd_tbl,
        )
        self.assertIn("100 | Nominal (20–25 °C) | none | none | 0–100 | none", zd_cross)

        # Notifications apply from installation when storage drops a pack below LEVEL_OK_MIN.
        notify_cmp = run_cli(
            "--light-presses", "4", "--notifications", "4",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--profile-compare", "--compare-temperature", "nominal",
            "--compare-storage-months", "30",
        )
        self.assertEqual(notify_cmp.returncode, 0, notify_cmp.stderr)
        notify_scen = bl.Scenario("Custom scenario", Decimal(4),
                                  self.constants.default_timer_wakes_per_day, Decimal(4))
        alk_30 = bl.simulate_lifecycle(
            alk_sd, notify_scen, self.constants,
            start_charge_pct=bl._effective_start_charge_pct(alk_sd, Decimal(100), Decimal(30), div_ma),
        )
        nimh_30 = bl.simulate_lifecycle(
            nimh_sd, notify_scen, self.constants,
            start_charge_pct=bl._effective_start_charge_pct(nimh_sd, Decimal(100), Decimal(30), div_ma),
        )
        self.assertGreater(alk_30.days_to_low, 0)
        self.assertEqual(nimh_30.days_to_low, 0)
        self.assertIn(
            f"Custom scenario | 30 | Nominal (20–25 °C) | "
            f"{alk_30.days_to_low} / {alk_30.days_to_replace} | "
            f"0 / {nimh_30.days_to_replace}",
            notify_cmp.stdout,
        )

        # All 10 default scenarios expand cleanly across 0 + stated storage months.
        all_sc = run_cli(
            "--profile-compare",
            "--compare-storage-months", "3",
            "--compare-storage-months", "6",
        )
        self.assertEqual(all_sc.returncode, 0, all_sc.stderr)
        _, all_comb = all_sc.stdout.split("\nBattery profile comparison", 1)
        all_tbl, _ = all_comb.split("\n\nProfile crossover summary", 1)
        all_rows = [line.strip().split(" | ") for line in all_tbl.splitlines() if " | " in line][1:]
        self.assertEqual(len(all_rows), 10 * 3 * 3)

        # Recomputes dynamically from parsed firmware constants (capacity, thresholds, event cost).
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            hdr = (ROOT_DIR / "firmware/battery_estimator.h").read_text(encoding="utf-8")
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_hdr, rep_h = re.subn(r"(okMinPercent\s*=\s*)40\.0f", r"\g<1>50.0f", hdr)
            changed_ino, rep_i1 = re.subn(r"(LEVEL_OK_MIN\s*=\s*)40\.0f", r"\g<1>50.0f", ino)
            changed_ino, rep_i2 = re.subn(r"(MAH_PER_LIGHT_PUSH\s*=\s*)[\d.]+f", r"\g<1>0.8f", changed_ino)
            self.assertEqual((rep_h, rep_i1, rep_i2), (1, 1, 1))
            (fw / "battery_estimator.h").write_text(changed_hdr, encoding="utf-8")
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            parsed = run_cli(
                "--root", tmp, "--profile-compare",
                "--nimh-self-discharge-pct-per-month", "1.25",
                "--compare-usage-pattern", "moderate",
                "--compare-temperature", "nominal",
                "--compare-storage-months", "24",
            )
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        c_mod = replace(
            self.constants,
            mah_per_light_push=Decimal("0.8"),
            level_ok_min=Decimal("50.0"),
        )
        _, _, mod_p, _ = bl._usage_pattern_scenarios(c_mod, Decimal(0), Decimal(0))
        nimh_p = replace(c_mod.nimh, self_discharge_pct_per_month=Decimal("1.25"))
        alk_24 = bl.simulate_lifecycle(
            c_mod.alkaline, mod_p, c_mod,
            start_charge_pct=bl._effective_start_charge_pct(c_mod.alkaline, Decimal(100), Decimal(24), div_ma),
        )
        nimh_24 = bl.simulate_lifecycle(
            nimh_p, mod_p, c_mod,
            start_charge_pct=bl._effective_start_charge_pct(nimh_p, Decimal(100), Decimal(24), div_ma),
        )
        self.assertEqual(nimh_24.days_to_low, 0)
        self.assertIn(
            f"Moderate use (4 presses/day, notify off) | 24 | Nominal (20–25 °C) | "
            f"{alk_24.days_to_low} / {alk_24.days_to_replace} | "
            f"0 / {nimh_24.days_to_replace}",
            parsed.stdout,
        )

    def test_cli_profile_compare_storage_preserves_charge_at_day_boundary(self):
        result = run_cli(
            "--light-presses", "13.26", "--timer-wakes", "0", "--divider-drain-ma", "0.02",
            "--profile-compare", "--compare-temperature", "nominal",
            "--compare-storage-months", "3", "--compare-start-charge-pct", "97.84",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        # Three months at 0.02 mA removes 43.2 mAh, leaving exactly 97.84% of
        # the 2000 mAh alkaline pack. It reaches 40% on day 200 and Low on day 201.
        self.assertIn("Custom scenario | 97.84% | 0 | Nominal (20–25 °C) | 201 / 287 |", result.stdout)
        self.assertIn("Custom scenario | 100% | 3 | Nominal (20–25 °C) | 201 / 287 |", result.stdout)

    def test_cli_profile_compare_storage_rejects_invalid_values(self):
        for bad in ("-1", "-0.1", "abc", "nan", "inf", "-inf", "1e12", ""):
            for flags in (("--profile-compare",), ()):
                with self.subTest(bad=bad, flags=flags):
                    out = run_cli(*flags, f"--compare-storage-months={bad}")
                    self.assertEqual(out.returncode, 2)
                    self.assertIn("INVALID: --compare-storage-months", out.stderr)
                    self.assertEqual(out.stdout, "")

        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(0), Decimal(0)), "nimh": (Decimal(0), Decimal(0))}
        for bad in (
            -1, Decimal("-0.1"), Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity"),
            bl.MAX_CLI_VALUE + 1, True, False, "abc", "", None,
        ):
            with self.subTest(direct_bad_months=bad):
                with self.assertRaises(ValueError):
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating, compare_storage_months=(bad,),
                    )
        for bad in (
            -1, Decimal("-0.1"), Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity"),
            bl.MAX_CLI_VALUE + 1, True, False, "abc", "",
        ):
            with self.subTest(direct_bad_divider=bad):
                with self.assertRaises(ValueError):
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating,
                        compare_storage_months=(Decimal(6),), storage_divider_ma=bad,
                    )

    def test_cli_profile_compare_timer_wake_duration_preserves_existing_abbreviations(self):
        args = (
            "--profile-compare",
            "--compare-usage-pattern", "moderate",
            "--compare-timer-wake-duration-s", "20",
        )
        full = run_cli(
            *args,
            "--compare-temperature", "winter",
            "--compare-sleep-ma", "0.2",
            "--compare-start-charge-pct", "90",
        )
        abbreviated = run_cli(
            *args,
            "--compare-t=winter",
            "--compare-s=0.2",
            "--compare-st=90",
        )
        self.assertEqual(full.returncode, 0, full.stderr)
        self.assertEqual(abbreviated.returncode, 0, abbreviated.stderr)
        self.assertEqual(abbreviated.stdout, full.stdout)
        self.assertEqual(abbreviated.stderr, full.stderr)

    def test_cli_profile_compare_timer_wake_duration_default_and_without_flag_reproduce_existing_outputs(self):
        # Omitting or stating only 10 reproduces the default comparison output byte-identically.
        for base_args, baseline_flags in (
            (("--profile-compare",),
             (("--compare-timer-wake-duration-s", "10"),
              ("--compare-timer-wake-duration-s", "10.0"),
              ("--compare-timer-wake-duration-s", "10", "--compare-timer-wake-duration-s", "10.0"))),
            (("--profile-compare", "--light-presses", "4", "--divider-drain"),
             (("--compare-timer-wake-duration-s", "10"), ("--compare-timer-wake-duration-s", "10.0"))),
            (("--profile-compare", "--compare-usage-pattern", "moderate",
              "--alkaline-self-discharge-pct-per-month", "0.25",
              "--nimh-self-discharge-pct-per-month", "1.25"),
             (("--compare-timer-wake-duration-s", "10"),)),
            (("--profile-compare", "--compare-usage-pattern", "moderate",
              "--compare-sleep-ma", "0.2", "--compare-divider-drain",
              "--compare-temperature", "winter", "--compare-start-charge-pct", "90",
              "--compare-notification-cadence", "4", "--compare-held-button-drain", "10",
              "--compare-storage-months", "6",
              "--derating-alkaline-pct-at-0c", "20", "--derating-nimh-pct-at-0c", "10"),
             (("--compare-timer-wake-duration-s", "10"), ("--compare-timer-wake-duration-s", "10.0"))),
            (("--profile-compare", "--light-presses", "4", "--timer-wake-duration-s", "20"),
             (("--compare-timer-wake-duration-s", "10"),)),
        ):
            baseline = run_cli(*base_args)
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            for duration_flags in baseline_flags:
                with self.subTest(base_args=base_args, duration_flags=duration_flags):
                    repeated = run_cli(*base_args, *duration_flags)
                    self.assertEqual(repeated.returncode, 0, repeated.stderr)
                    self.assertEqual(repeated.stdout, baseline.stdout)

        # Direct helper calls with empty or 10-only compare_timer_wake_duration_s match default calls.
        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(20), Decimal(5)), "nimh": (Decimal(10), Decimal(3))}
        for kwargs in (
            {},
            {"compare_sleep_ma": (Decimal("0.2"),)},
            {"compare_temperatures": ("winter",)},
            {"compare_usage_patterns": ("moderate",)},
            {"compare_start_charge_pcts": (Decimal(90),)},
            {"compare_divider_drain_ma": (Decimal("0.05"),)},
            {"compare_notification_cadences": (Decimal(4),)},
            {"compare_held_button_cycles": (Decimal(10),)},
            {"compare_storage_months": (Decimal(6),)},
            {
                "compare_sleep_ma": (Decimal("0.2"),),
                "compare_temperatures": ("winter",),
                "compare_usage_patterns": ("moderate",),
                "compare_start_charge_pcts": (Decimal(90),),
                "compare_divider_drain_ma": (Decimal("0.05"),),
                "compare_notification_cadences": (Decimal(4),),
                "compare_held_button_cycles": (Decimal(10),),
                "compare_storage_months": (Decimal(6),),
            },
        ):
            with self.subTest(kwargs=kwargs):
                default_text = bl._format_profile_comparison(
                    scenarios, self.constants, profiles, derating, **kwargs,
                )
                for base_arg in ((), (Decimal(10),), (Decimal(10), Decimal("10.0"))):
                    self.assertEqual(
                        bl._format_profile_comparison(
                            scenarios, self.constants, profiles, derating,
                            compare_timer_wake_duration_s=base_arg, **kwargs,
                        ),
                        default_text,
                    )

        # Without --profile-compare, --compare-timer-wake-duration-s leaves all other outputs byte-identical.
        for base_args in (
            (),
            ("--light-presses", "4"),
            ("--sleep-ma", "0.2", "--profile", "nimh", "--weekly-rhythm"),
            ("--year-profile", "--away-month", "8", "--usage-patterns"),
            ("--sleep-ma", "0.2", "--timer-wake-duration-s", "20"),
        ):
            baseline = run_cli(*base_args)
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            for extra in (
                ("--compare-timer-wake-duration-s", "20"),
                ("--compare-timer-wake-duration-s", "1", "--compare-timer-wake-duration-s", "5"),
            ):
                with self.subTest(without_compare=base_args, extra=extra):
                    with_wake = run_cli(*base_args, *extra)
                    self.assertEqual(with_wake.returncode, 0, with_wake.stderr)
                    self.assertEqual(with_wake.stdout, baseline.stdout)

    def test_cli_profile_compare_timer_wake_duration_compares_stated_durations_and_cross_checks_inputs(self):
        base_args = (
            "--profile", "alkaline", "--light-presses", "4", "--sleep-ma", "0.2",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        main_only = run_cli(*base_args)
        full_cmp = run_cli(*base_args, "--profile-compare")
        wake_296 = run_cli(
            "--light-presses", "4", "--sleep-ma", "0.2",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--timer-wake-duration-s", "1", "--timer-wake-duration-s", "5",
            "--timer-wake-duration-s", "20",
        )
        compared = run_cli(
            *base_args, "--profile-compare",
            "--compare-timer-wake-duration-s", "20",
            "--compare-timer-wake-duration-s", "5.0",
            "--compare-timer-wake-duration-s", "5",
            "--compare-timer-wake-duration-s", "1",
            "--compare-timer-wake-duration-s", "10",
        )
        for res in (main_only, full_cmp, wake_296, compared):
            self.assertEqual(res.returncode, 0, res.stderr)

        report, combined = compared.stdout.split("\nBattery profile comparison", 1)
        table, crossover = combined.split("\n\nProfile crossover summary", 1)
        self.assertEqual(report, main_only.stdout)
        self.assertNotIn("NiMH AA x5", report)
        self.assertIn(
            "Timer wake durations compared: 1 s (0.03 mAh/wake), 5 s (0.15 mAh/wake), "
            "10 s (0.3 mAh/wake, baseline), 20 s (0.6 mAh/wake).",
            table,
        )
        self.assertIn(
            "Assumption: 0.3 mAh placeholder represents a 10 s active wake duration "
            "(derived average wake current: 108 mA = 0.3 mAh / (10 s / 3600 s/h); not a measurement).",
            table,
        )
        self.assertIn(
            "Assumed wake charge = 0.3 mAh × (d / 10 s), so 10 s reproduces the firmware placeholder cost; "
            "standing deep-sleep drain keeps the 24 h framing.",
            table,
        )
        self.assertIn(
            "Sweeps 0–100 light presses/day (step 1) with timer 4/day, notify 0/day on Low/Replace, lock 0/day, "
            "and the compared timer wake durations plus the report's "
            "sleep, divider, self-discharge and temperature derating inputs.",
            crossover,
        )
        self.assertIn(
            "Each row scales the placeholder timer wake cost linearly from the 10 s baseline (0.3 mAh/wake).",
            crossover,
        )
        lower = combined.lower()
        for word in ("recommend", "prefer", "choose", "better", "best", "should"):
            self.assertNotIn(word, lower)

        # 10 s baseline rows match default --profile-compare identically in both table and crossover.
        _, full_combined = full_cmp.stdout.split("\nBattery profile comparison", 1)
        full_table, full_cross = full_combined.split("\n\nProfile crossover summary", 1)
        full_table_rows = [line.strip().split(" | ") for line in full_table.splitlines() if " | " in line][1:]
        full_cross_rows = [line.strip().split(" | ") for line in full_cross.splitlines() if " | " in line][1:]
        got_table_rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line]
        got_cross_rows = [line.strip().split(" | ") for line in crossover.splitlines() if " | " in line]
        self.assertEqual(
            got_table_rows[0],
            [
                "Scenario", "Timer wake duration (s)", "Timer wake drain (mAh/day)",
                "Temperature", "Alkaline AA x4", "NiMH AA x5",
            ],
        )
        self.assertEqual(
            got_cross_rows[0],
            [
                "Timer wake duration (s)", "Temperature",
                "Alkaline AA x4 longer (presses/day)", "NiMH AA x5 longer (presses/day)",
                "Equal (presses/day)", "Crossover (presses/day)",
            ],
        )
        self.assertEqual(len(got_table_rows), 1 + 4 * 3)
        self.assertEqual(len(got_cross_rows), 1 + 4 * 3)
        self.assertEqual(
            [[row[0], row[3], row[4], row[5]] for row in got_table_rows[1:] if row[1] == "10"],
            full_table_rows,
        )
        self.assertEqual(
            [row[1:] for row in got_cross_rows[1:] if row[0] == "10"],
            full_cross_rows,
        )

        # Cross-check nominal rows against #296 --timer-wake-duration-s and all rows against
        # direct simulate_lifecycle(..., replace(constants, mah_per_timer_wake=...)).
        _, w296_section = wake_296.stdout.split("\nTimer wake duration sensitivity", 1)
        _, w296_days = w296_section.split("Estimated Low / Replace days at nominal capacity", 1)
        w296_by_profile = {}
        for line in w296_days.splitlines():
            if line.strip().startswith("Custom scenario | "):
                parts = [part.strip() for part in line.strip().split(" | ")]
                w296_by_profile[parts[1]] = [cell.split(" (")[0] for cell in parts[2:]]
        alk_sd = replace(self.constants.alkaline, self_discharge_pct_per_month=Decimal("0.25"))
        nimh_sd = replace(self.constants.nimh, self_discharge_pct_per_month=Decimal("1.25"))
        scen = bl.Scenario("Custom scenario", Decimal(4), self.constants.default_timer_wakes_per_day,
                           Decimal(0), sleep_ma=Decimal("0.2"))
        derating_pairs = ((Decimal(0), Decimal(0)), (Decimal(20), Decimal(10)), (Decimal(5), Decimal(3)))
        for idx, (dur, drain_str) in enumerate((
            (Decimal(1), "0.12"),
            (Decimal(5), "0.6"),
            (Decimal(10), "1.2"),
            (Decimal(20), "2.4"),
        )):
            charge = bl.timer_wake_charge_mah(self.constants, dur)
            c_dur = replace(self.constants, mah_per_timer_wake=charge)
            for t_idx, (alk_der, nimh_der) in enumerate(derating_pairs):
                row = got_table_rows[1 + 3 * idx + t_idx]
                self.assertEqual(row[1], str(dur))
                self.assertEqual(row[2], drain_str)
                ra = bl.simulate_lifecycle(alk_sd, scen, c_dur, temperature_derating_pct=alk_der)
                rn = bl.simulate_lifecycle(nimh_sd, scen, c_dur, temperature_derating_pct=nimh_der)
                expected_a = f"{ra.days_to_low} / {ra.days_to_replace}"
                expected_n = f"{rn.days_to_low} / {rn.days_to_replace}"
                self.assertEqual(row[4], expected_a)
                self.assertEqual(row[5], expected_n)
                if t_idx == 0:
                    self.assertEqual(expected_a, w296_by_profile["Alkaline AA x4"][idx])
                    self.assertEqual(expected_n, w296_by_profile["NiMH AA x5"][idx])

        # Winter crossover shifts downward as longer timer wakes raise daily drain.
        winter_cross = [row for row in got_cross_rows[1:] if row[1] == "Winter (0 °C)"]
        self.assertEqual(winter_cross[0], ["1", "Winter (0 °C)", "0–8", "12–100", "9–11", "12 (equal at 9–11)"])
        self.assertEqual(winter_cross[1], ["5", "Winter (0 °C)", "0–8", "11–100", "9–10", "11 (equal at 9–10)"])
        self.assertEqual(winter_cross[2], ["10", "Winter (0 °C)", "0–5", "10–100", "6–9", "10 (equal at 6–9)"])
        self.assertEqual(winter_cross[3], ["20", "Winter (0 °C)", "0–2", "7–100", "3–6", "7 (equal at 3–6)"])

        # Boundary durations (0 s, fractional 0.5 s, and max 86400 s).
        bounds = run_cli(
            "--light-presses", "4", "--profile-compare", "--compare-temperature", "nominal",
            "--compare-timer-wake-duration-s", "0",
            "--compare-timer-wake-duration-s", "0.5",
            "--compare-timer-wake-duration-s", "86400",
        )
        self.assertEqual(bounds.returncode, 0, bounds.stderr)
        _, b_comb = bounds.stdout.split("\nBattery profile comparison", 1)
        b_tbl, b_cross = b_comb.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Timer wake durations compared: 0 s (0 mAh/wake), 0.5 s (0.015 mAh/wake), "
            "10 s (0.3 mAh/wake, baseline), 86400 s (2592 mAh/wake).",
            b_tbl,
        )
        self.assertIn("Custom scenario | 0 | 0 | Nominal (20–25 °C) |", b_tbl)
        self.assertIn("Custom scenario | 0.5 | 0.06 | Nominal (20–25 °C) |", b_tbl)
        self.assertIn("Custom scenario | 86400 | 10368 | Nominal (20–25 °C) | 1 / 1 | 1 / 1", b_tbl)
        self.assertIn("86400 | Nominal (20–25 °C) | none | none | 0–100 | none", b_cross)

        # Composes independently with --timer-wake-duration-s without altering either section.
        both = run_cli(
            *base_args, "--profile-compare",
            "--compare-timer-wake-duration-s", "20",
            "--timer-wake-duration-s", "5",
        )
        self.assertEqual(both.returncode, 0, both.stderr)
        self.assertIn(
            "Timer wake durations compared: 10 s (0.3 mAh/wake, baseline), 20 s (0.6 mAh/wake).",
            both.stdout,
        )
        self.assertIn("\nTimer wake duration sensitivity (analysis assumptions)", both.stdout)
        self.assertIn("5 s (assumed) | 10 s (baseline)", both.stdout)

    def test_cli_profile_compare_timer_wake_duration_combines_with_all_compare_options_unbounded_and_parsed_costs(self):
        # Combines all nine --compare-* options together.
        base_args = (
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        eight_flags = (
            "--profile-compare",
            "--compare-usage-pattern", "moderate", "--compare-usage-pattern", "heavy",
            "--compare-sleep-ma", "0.2",
            "--compare-divider-drain",
            "--compare-temperature", "winter",
            "--compare-start-charge-pct", "90",
            "--compare-notification-cadence", "4",
            "--compare-held-button-drain", "10",
            "--compare-storage-months", "6",
        )
        without_wake = run_cli(*base_args, *eight_flags)
        combined_cmp = run_cli(*base_args, *eight_flags, "--compare-timer-wake-duration-s", "20")
        self.assertEqual(without_wake.returncode, 0, without_wake.stderr)
        self.assertEqual(combined_cmp.returncode, 0, combined_cmp.stderr)

        _, comb = combined_cmp.stdout.split("\nBattery profile comparison", 1)
        table, crossover = comb.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Timer wake durations compared: 10 s (0.3 mAh/wake, baseline), 20 s (0.6 mAh/wake).",
            table,
        )
        self.assertIn(
            "Sweeps 0–100 light presses/day (step 1) with timer 4/day, lock 0/day, "
            "and the compared sleep currents, divider drains, starting charges, notification cadences, "
            "held-button drains, storage periods and timer wake durations plus the report's "
            "self-discharge and temperature derating inputs at the compared temperature.",
            crossover,
        )
        self.assertIn(
            "Each row scales the placeholder timer wake cost linearly from the 10 s baseline (0.3 mAh/wake).",
            crossover,
        )

        table_rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line]
        cross_rows = [line.strip().split(" | ") for line in crossover.splitlines() if " | " in line]
        self.assertEqual(table_rows[0], [
            "Baseline scenario", "Board sleep input (mA)", "Divider drain (mA)",
            "Total standing drain incl. divider (mAh/day)", "Starting charge (%)",
            "Notification cadence (attempts/day)", "Added drain once Low/Replace (mAh/day)",
            "Extra light-press wake cycles/day", "Extra drain (mAh/day)",
            "Storage months", "Timer wake duration (s)", "Timer wake drain (mAh/day)",
            "Temperature", "Alkaline AA x4", "NiMH AA x5",
        ])
        self.assertEqual(cross_rows[0], [
            "Board sleep input (mA)", "Divider drain (mA)", "Starting charge (%)",
            "Notification cadence (attempts/day)", "Extra light-press wake cycles/day",
            "Storage months", "Timer wake duration (s)", "Temperature",
            "Alkaline AA x4 longer (presses/day)", "NiMH AA x5 longer (presses/day)",
            "Equal (presses/day)", "Crossover (presses/day)",
        ])
        self.assertEqual(len(table_rows), 1 + 2 * 2 * 2 * 2 * 2 * 2 * 2 * 2)
        self.assertEqual(len(cross_rows), 1 + 2 * 2 * 2 * 2 * 2 * 2 * 2)

        # Every 10 s row matches the 8-option run without --compare-timer-wake-duration-s identically.
        _, ww_comb = without_wake.stdout.split("\nBattery profile comparison", 1)
        ww_tbl, ww_cross = ww_comb.split("\n\nProfile crossover summary", 1)
        ww_tbl_rows = [line.strip().split(" | ") for line in ww_tbl.splitlines() if " | " in line][1:]
        ww_cross_rows = [line.strip().split(" | ") for line in ww_cross.splitlines() if " | " in line][1:]
        self.assertEqual(
            [[*r[:10], *r[12:]] for r in table_rows[1:] if r[10] == "10"],
            ww_tbl_rows,
        )
        self.assertEqual(
            [[*r[:6], *r[7:]] for r in cross_rows[1:] if r[6] == "10"],
            ww_cross_rows,
        )

        # Cross-check a fully combined 9-option row against direct simulate_lifecycle.
        alk_sd = replace(self.constants.alkaline, self_discharge_pct_per_month=Decimal("0.25"))
        nimh_sd = replace(self.constants.nimh, self_discharge_pct_per_month=Decimal("1.25"))
        div_ma = bl.divider_standing_drain_ma()
        _, _, mod_s, _ = bl._usage_pattern_scenarios(self.constants, Decimal("0.2"), div_ma)
        combined_scen = replace(mod_s, light_presses_per_day=Decimal(14), notifications_per_day=Decimal(4))
        c_20 = replace(self.constants, mah_per_timer_wake=bl.timer_wake_charge_mah(self.constants, Decimal(20)))
        alk_res = bl.simulate_lifecycle(
            alk_sd, combined_scen, c_20, temperature_derating_pct=Decimal(20),
            start_charge_pct=bl._effective_start_charge_pct(alk_sd, Decimal(90), Decimal(6), div_ma),
        )
        nimh_res = bl.simulate_lifecycle(
            nimh_sd, combined_scen, c_20, temperature_derating_pct=Decimal(10),
            start_charge_pct=bl._effective_start_charge_pct(nimh_sd, Decimal(90), Decimal(6), div_ma),
        )
        div_label = bl._fmt_estimated_drain(div_ma)
        row_9 = next(
            r for r in table_rows[1:]
            if r[:12] == [
                "Moderate use (4 presses/day, notify off)", "0.2", div_label, "5.454545",
                "90%", "4", "6", "10", "4", "6", "20", "2.4",
            ]
        )
        self.assertEqual(row_9[13], f"{alk_res.days_to_low} / {alk_res.days_to_replace}")
        self.assertEqual(row_9[14], f"{nimh_res.days_to_low} / {nimh_res.days_to_replace}")

        # Pairwise combinations verify crossover prose and headers.
        for extra_flags, expected_prose in (
            (("--compare-sleep-ma", "0.2"),
             "and the compared sleep currents and timer wake durations plus the report's "
             "divider, self-discharge and temperature derating inputs at the compared temperature."),
            (("--compare-divider-drain",),
             "and the compared divider drains and timer wake durations plus the report's "
             "sleep, self-discharge and temperature derating inputs at the compared temperature."),
            (("--compare-start-charge-pct", "90"),
             "and the compared starting charges and timer wake durations plus the report's "
             "sleep, divider, self-discharge and temperature derating inputs at the compared temperature."),
            (("--compare-notification-cadence", "4"),
             "and the compared notification cadences and timer wake durations plus the report's "
             "sleep, divider, self-discharge and temperature derating inputs at the compared temperature."),
            (("--compare-held-button-drain", "10"),
             "and the compared held-button drains and timer wake durations plus the report's "
             "sleep, divider, self-discharge and temperature derating inputs at the compared temperature."),
            (("--compare-storage-months", "6"),
             "and the compared storage periods and timer wake durations plus the report's "
             "sleep, divider, self-discharge and temperature derating inputs at the compared temperature."),
        ):
            with self.subTest(extra_flags=extra_flags):
                pair = run_cli(
                    "--light-presses", "4", "--profile-compare",
                    "--compare-temperature", "nominal",
                    "--compare-timer-wake-duration-s", "20",
                    *extra_flags,
                )
                self.assertEqual(pair.returncode, 0, pair.stderr)
                self.assertIn(expected_prose, pair.stdout)

        # Zero-drain unbounded behavior at 0 s on Idle and with --timer-wakes 0.
        idle_zero = run_cli(
            "--profile-compare",
            "--compare-usage-pattern", "idle",
            "--compare-temperature", "nominal",
            "--compare-timer-wake-duration-s", "0",
        )
        self.assertEqual(idle_zero.returncode, 0, idle_zero.stderr)
        _, iz_comb = idle_zero.stdout.split("\nBattery profile comparison", 1)
        iz_tbl, iz_cross = iz_comb.split("\n\nProfile crossover summary", 1)
        self.assertIn(
            "Idle (timer only, notify off) | 0 | 0 | Nominal (20–25 °C) | "
            "unbounded / unbounded | unbounded / unbounded",
            iz_tbl,
        )
        self.assertIn("0 | Nominal (20–25 °C) | 1–100 | none | 0 | none", iz_cross)

        no_timer = run_cli(
            "--timer-wakes", "0", "--profile-compare",
            "--compare-temperature", "nominal",
            "--compare-timer-wake-duration-s", "20",
        )
        self.assertEqual(no_timer.returncode, 0, no_timer.stderr)
        self.assertIn(
            "Custom scenario | 10 | 0 | Nominal (20–25 °C) | unbounded / unbounded | unbounded / unbounded",
            no_timer.stdout,
        )
        self.assertIn(
            "Custom scenario | 20 | 0 | Nominal (20–25 °C) | unbounded / unbounded | unbounded / unbounded",
            no_timer.stdout,
        )

        # All 10 default scenarios expand cleanly across 10 s + stated durations with per-scenario wake drain.
        all_sc = run_cli(
            "--profile-compare",
            "--compare-timer-wake-duration-s", "5",
            "--compare-timer-wake-duration-s", "20",
        )
        self.assertEqual(all_sc.returncode, 0, all_sc.stderr)
        _, all_comb = all_sc.stdout.split("\nBattery profile comparison", 1)
        all_tbl, _ = all_comb.split("\n\nProfile crossover summary", 1)
        all_rows = [line.strip().split(" | ") for line in all_tbl.splitlines() if " | " in line][1:]
        self.assertEqual(len(all_rows), 10 * 3 * 3)
        self.assertIn("Infrequent timer (1 wake/day, notify off) | 20 | 0.6 | Nominal (20–25 °C) |", all_tbl)
        self.assertIn("Idle (timer only, notify off) | 20 | 2.4 | Nominal (20–25 °C) |", all_tbl)
        self.assertIn("Frequent timer (12 wakes/day, notify off) | 20 | 7.2 | Nominal (20–25 °C) |", all_tbl)

        # Recomputes dynamically from parsed firmware constants (MAH_PER_TIMER_WAKE and TIMER_WAKEUP_US).
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            hdr = (ROOT_DIR / "firmware/battery_estimator.h").read_text(encoding="utf-8")
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, rep_i1 = re.subn(r"(MAH_PER_TIMER_WAKE\s*=\s*)[\d.]+f", r"\g<1>0.5f", ino)
            changed_ino, rep_i2 = re.subn(r"(TIMER_WAKEUP_US\s*=\s*)6ULL", r"\g<1>4ULL", changed_ino)
            self.assertEqual((rep_i1, rep_i2), (1, 1))
            (fw / "battery_estimator.h").write_text(hdr, encoding="utf-8")
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            parsed = run_cli(
                "--root", tmp, "--profile-compare",
                "--compare-usage-pattern", "moderate",
                "--compare-temperature", "nominal",
                "--compare-timer-wake-duration-s", "20",
            )
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        self.assertIn(
            "Timer wake durations compared: 10 s (0.5 mAh/wake, baseline), 20 s (1 mAh/wake).",
            parsed.stdout,
        )
        self.assertIn(
            "Assumption: 0.5 mAh placeholder represents a 10 s active wake duration "
            "(derived average wake current: 180 mA = 0.5 mAh / (10 s / 3600 s/h); not a measurement).",
            parsed.stdout,
        )
        c_mod = replace(
            self.constants,
            mah_per_timer_wake=Decimal("0.5"),
            default_timer_wakes_per_day=Decimal(6),
        )
        _, _, mod_p, _ = bl._usage_pattern_scenarios(c_mod, Decimal(0), Decimal(0))
        c_mod_20 = replace(c_mod, mah_per_timer_wake=Decimal(1))
        alk_20 = bl.simulate_lifecycle(c_mod.alkaline, mod_p, c_mod_20)
        nimh_20 = bl.simulate_lifecycle(c_mod.nimh, mod_p, c_mod_20)
        self.assertIn(
            f"Moderate use (4 presses/day, notify off) | 20 | 6 | Nominal (20–25 °C) | "
            f"{alk_20.days_to_low} / {alk_20.days_to_replace} | "
            f"{nimh_20.days_to_low} / {nimh_20.days_to_replace}",
            parsed.stdout,
        )

    def test_cli_profile_compare_timer_wake_duration_rejects_invalid_values(self):
        for bad in ("-1", "-0.1", "86400.1", "86401", "abc", "nan", "inf", "-inf", "1e12", ""):
            for flags in (("--profile-compare",), ()):
                with self.subTest(bad=bad, flags=flags):
                    out = run_cli(*flags, f"--compare-timer-wake-duration-s={bad}")
                    self.assertEqual(out.returncode, 2)
                    self.assertIn("INVALID: --compare-timer-wake-duration-s", out.stderr)
                    self.assertEqual(out.stdout, "")

        scenarios = bl.default_scenarios(self.constants)
        profiles = (self.constants.alkaline, self.constants.nimh)
        derating = {"alkaline": (Decimal(0), Decimal(0)), "nimh": (Decimal(0), Decimal(0))}
        for bad in (
            -1, Decimal("-0.1"), Decimal("86400.1"), bl.MAX_TIMER_WAKE_DURATION_S + 1,
            Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity"),
            True, False, "abc", "", None,
        ):
            with self.subTest(direct_bad_duration=bad):
                with self.assertRaises(ValueError):
                    bl._format_profile_comparison(
                        scenarios, self.constants, profiles, derating,
                        compare_timer_wake_duration_s=(bad,),
                    )

    def test_cli_weekly_rhythm_counts_partial_weeks_and_keeps_flat_baseline(self):
        baseline = run_cli()
        rhythm = run_cli("--weekly-rhythm")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(rhythm.returncode, 0, rhythm.stderr)
        report, table = rhythm.stdout.split("\nWeekly usage rhythm", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("estimates only, based on placeholder event costs", table)
        self.assertIn("Low / Replace (days)", table)
        self.assertIn("Each week starts Monday", table)
        rows = [line.strip() for line in table.splitlines() if " | " in line]
        self.assertEqual(rows, [
            "Rhythm | Presses/weekday | Presses/weekend day | Presses/week | Alkaline AA x4 | NiMH AA x5",
            "Flat moderate | 4 | 4 | 28 | 429 / 608 | 408 / 577",
            "Weekend-heavy | 2 | 8 | 26 | 448 / 635 | 426 / 602",
            "Weekend-heavy (same total as flat moderate) | 2 | 9 | 28 | 430 / 608 | 408 / 578",
        ])

    def test_cli_weekly_rhythm_uses_nominal_inputs_for_both_profiles(self):
        args = ("--profile", "alkaline", "--sleep-ma", "0.2", "--divider-drain-ma", "0.05",
                "--nimh-self-discharge-pct-per-month", "1.25", "--derating-nimh-pct-at-0c", "10",
                "--light-presses", "42", "--timer-wakes", "0", "--notifications", "4", "--lock-cycles", "2",
                "--combined-spread", "--usage-patterns", "--profile-compare")
        baseline = run_cli(*args)
        rhythm = run_cli(*args, "--weekly-rhythm")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(rhythm.returncode, 0, rhythm.stderr)
        report, table = rhythm.stdout.split("\nWeekly usage rhythm", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("4 timer wakes/day from firmware, zero notifications and zero lock cycles", table)
        self.assertIn("Flat moderate | 4 | 4 | 28 | 137 / 194 | 119 / 169", table)
        self.assertIn("Weekend-heavy | 2 | 8 | 26 | 139 / 196 | 121 / 171", table)

    def test_cli_weekly_rhythm_neutral_temperature_reproduces_existing_output(self):
        for base_args in (
            ("--weekly-rhythm",),
            ("--profile", "nimh", "--sleep-ma", "0.2", "--divider-drain",
             "--alkaline-self-discharge-pct-per-month", "0.25",
             "--nimh-self-discharge-pct-per-month", "1.25", "--weekly-rhythm"),
        ):
            with self.subTest(base_args=base_args):
                baseline = run_cli(*base_args)
                neutral = run_cli(
                    *base_args,
                    "--derating-alkaline-pct-at-0c", "0", "--derating-alkaline-pct-at-40c", "0",
                    "--derating-nimh-pct-at-0c", "0", "--derating-nimh-pct-at-40c", "0",
                )
                self.assertEqual(baseline.returncode, 0, baseline.stderr)
                self.assertEqual(neutral.returncode, 0, neutral.stderr)
                self.assertEqual(neutral.stdout, baseline.stdout)
                _, table = neutral.stdout.split("\nWeekly usage rhythm", 1)
                self.assertNotIn("Temperature sensitivity", table)

    def test_cli_weekly_rhythm_temperature_derating_composes_with_year_profile_model(self):
        args = (
            "--sleep-ma", "0.2",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
        )
        baseline = run_cli(*args)
        rhythm = run_cli(*args, "--weekly-rhythm")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(rhythm.returncode, 0, rhythm.stderr)
        report, table = rhythm.stdout.split("\nWeekly usage rhythm", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("Temperature sensitivity (capacity derating assumptions) — Low / Replace (days)", table)
        self.assertIn("Alkaline AA x4: 20% at 0 °C, 5% at 40 °C", table)
        self.assertIn("NiMH AA x5: 10% at 0 °C, 3% at 40 °C", table)
        rows = [line.strip() for line in table.splitlines() if " | " in line]
        self.assertEqual(rows, [
            "Rhythm | Presses/weekday | Presses/weekend day | Presses/week | Alkaline AA x4 | NiMH AA x5",
            "Flat moderate | 4 | 4 | 28 | 158 / 224 | 151 / 213",
            "Weekend-heavy | 2 | 8 | 26 | 161 / 228 | 153 / 216",
            "Weekend-heavy (same total as flat moderate) | 2 | 9 | 28 | 159 / 224 | 151 / 213",
            "Rhythm | Profile | Nominal (20–25 °C) | Winter (0 °C) | Summer (40 °C)",
            "Flat moderate | Alkaline AA x4 | 158 / 224 | 127 / 179 | 151 / 213",
            "Flat moderate | NiMH AA x5 | 151 / 213 | 136 / 192 | 146 / 207",
            "Weekend-heavy | Alkaline AA x4 | 161 / 228 | 129 / 182 | 153 / 216",
            "Weekend-heavy | NiMH AA x5 | 153 / 216 | 138 / 195 | 148 / 210",
            "Weekend-heavy (same total as flat moderate) | Alkaline AA x4 | 159 / 224 | 127 / 180 | 151 / 213",
            "Weekend-heavy (same total as flat moderate) | NiMH AA x5 | 151 / 213 | 136 / 192 | 146 / 207",
        ])

        # Cross-check against simulate_lifecycle (flat) and year-profile all-season derating (all rhythms).
        derating_by_profile = {
            "alkaline": (Decimal(20), Decimal(5)),
            "nimh": (Decimal(10), Decimal(3)),
        }
        rhythms = bl._weekly_rhythms(self.constants, Decimal("0.2"), Decimal(0))
        profiles = (self.constants.alkaline, self.constants.nimh)
        temp_rows = rows[5:]
        row_index = 0
        for key, (name, weekday, weekend) in rhythms.items():
            for profile in profiles:
                cold, hot = derating_by_profile[profile.key]
                weekday_mah = bl._base_daily_mah(profile, weekday, self.constants)
                weekend_mah = bl._base_daily_mah(profile, weekend, self.constants)
                expected_cells = []
                for season, rate in ((None, Decimal(0)), (0, cold), (40, hot)):
                    year_days = bl._year_profile_transition_days(
                        profile, weekday_mah, weekend_mah, [season] * bl.YEAR_PROFILE_MONTHS,
                        (cold, hot), self.constants,
                    )
                    formatted = bl._format_day_pair(year_days)
                    self.assertEqual(
                        bl._weekly_transition_days(
                            profile, weekday, weekend, self.constants, temperature_derating_pct=rate,
                        ),
                        formatted,
                    )
                    if key == "flat":
                        sim = bl.simulate_lifecycle(
                            profile, weekday, self.constants, temperature_derating_pct=rate,
                        )
                        self.assertEqual(formatted, f"{sim.days_to_low} / {sim.days_to_replace}")
                    expected_cells.append(formatted)
                self.assertEqual(temp_rows[row_index], " | ".join([name, profile.label, *expected_cells]))
                row_index += 1

    def test_cli_weekly_rhythm_temperature_derating_handles_unselected_profile_self_discharge_and_zero_drain(self):
        # Unselected profile derating still appears in weekly rhythm for both profiles
        # while the main report stays unchanged, and self-discharge keeps its nominal basis.
        args = (
            "--profile", "alkaline", "--sleep-ma", "0.2", "--divider-drain-ma", "0.05",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--derating-nimh-pct-at-0c", "10",
        )
        baseline = run_cli(*args)
        rhythm = run_cli(*args, "--weekly-rhythm")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(rhythm.returncode, 0, rhythm.stderr)
        report, table = rhythm.stdout.split("\nWeekly usage rhythm", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertNotIn("Temperature sensitivity", report)
        self.assertIn("Alkaline AA x4: 0% at 0 °C, 0% at 40 °C", table)
        self.assertIn("NiMH AA x5: 10% at 0 °C, 0% at 40 °C", table)
        nimh = replace(self.constants.nimh, self_discharge_pct_per_month=Decimal("1.25"))
        _, _, moderate, _ = bl._usage_pattern_scenarios(self.constants, Decimal("0.2"), Decimal("0.05"))
        nimh_nom = bl.simulate_lifecycle(nimh, moderate, self.constants)
        nimh_cold = bl.simulate_lifecycle(nimh, moderate, self.constants, temperature_derating_pct=Decimal(10))
        self.assertIn(
            f"Flat moderate | NiMH AA x5 | {nimh_nom.days_to_low} / {nimh_nom.days_to_replace} | "
            f"{nimh_cold.days_to_low} / {nimh_cold.days_to_replace} | "
            f"{nimh_nom.days_to_low} / {nimh_nom.days_to_replace}",
            table,
        )

        # Parsed zero event costs produce unbounded estimates across all temperatures cleanly.
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            ino, n1 = re.subn(r"(MAH_PER_LIGHT_PUSH\s*=\s*)[\d.]+f", r"\g<1>0.0f", ino)
            ino, n2 = re.subn(r"(MAH_PER_TIMER_WAKE\s*=\s*)[\d.]+f", r"\g<1>0.0f", ino)
            self.assertEqual((n1, n2), (1, 1))
            (fw / "door_lock.ino").write_text(ino, encoding="utf-8")
            unbounded = run_cli(
                "--root", tmp, "--weekly-rhythm", "--derating-alkaline-pct-at-0c", "20",
            )
        self.assertEqual(unbounded.returncode, 0, unbounded.stderr)
        _, unbounded_table = unbounded.stdout.split("\nWeekly usage rhythm", 1)
        self.assertIn(
            "Flat moderate | Alkaline AA x4 | " + " | ".join(["unbounded / unbounded"] * 3),
            unbounded_table,
        )

        # Direct helper validation rejects invalid derating percentages.
        _, light, moderate, _ = bl._usage_pattern_scenarios(self.constants, Decimal(0), Decimal(0))
        for bad in (Decimal(-1), Decimal(100), Decimal("NaN"), Decimal("Infinity")):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    bl._weekly_transition_days(
                        self.constants.alkaline, light, moderate, self.constants, temperature_derating_pct=bad,
                    )

    def test_cli_year_profile_matches_neutral_moderate_pattern(self):
        args = ("--sleep-ma", "0.2", "--usage-patterns")
        baseline = run_cli(*args)
        forecast = run_cli(*args, "--year-profile")
        self.assertEqual(forecast.returncode, 0, forecast.stderr)
        report, table = forecast.stdout.split("\nYear profile", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("estimates only, based on assumptions", table)
        self.assertIn("Flat moderate", table)
        rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line]
        months = range(1, 13)
        self.assertEqual([row[0] for row in rows[1:13]], list(map(str, months)))
        moderate = bl.default_scenarios(self.constants, sleep_ma=Decimal("0.2"))[2]
        days_per_month = bl.SELF_DISCHARGE_MONTH_DAYS
        for column, profile in enumerate((self.constants.alkaline, self.constants.nimh), start=2):
            result = bl.simulate_lifecycle(profile, moderate, self.constants)
            percentages = [
                bl.percent_from_consumed_mah(profile, month * days_per_month * result.ok_daily_mah)
                for month in months
            ]
            self.assertEqual([row[column] for row in rows[1:13]], [f"{pct:.2f}%" for pct in percentages])
            for row, day in zip(rows[13:], (result.days_to_low, result.days_to_replace)):
                self.assertEqual(row[column], str(1 + int((day - 1) // days_per_month)))

    def test_cli_year_profile_composes_rhythm_seasons_and_self_discharge(self):
        forecast = run_cli(
            "--profile", "alkaline", "--year-profile", "--year-rhythm", "weekend-heavy",
            "--winter-month", "1", "--summer-month", "7",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "60",
            "--derating-nimh-pct-at-0c", "95", "--derating-nimh-pct-at-40c", "3",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
        )
        self.assertEqual(forecast.returncode, 0, forecast.stderr)
        _, table = forecast.stdout.split("\nYear profile", 1)
        self.assertIn("Month | Assumed temperature | Alkaline AA x4 | NiMH AA x5", table)
        self.assertIn("1 | Winter (0 °C) | 94.74% | 0.00%", table)
        self.assertIn("2 | Nominal (20–25 °C) | 91.58% | 89.16%", table)
        self.assertIn("7 | Summer (40 °C) | 25.12% | 60.38%", table)
        self.assertIn("First Low month | — | 7 | 1", table)
        self.assertIn("First Replace month | — | not reached | 1", table)

    def test_cli_year_profile_rejects_invalid_season_months(self):
        for args in (("--winter-month", "0"), ("--summer-month", "13"),
                     ("--winter-month", "1", "--summer-month", "1")):
            with self.subTest(args=args):
                result = run_cli("--year-profile", *args)
                self.assertEqual(result.returncode, 2)
                self.assertIn("error:", result.stderr)
                self.assertIn("month", result.stderr.split("error:", 1)[1])

    def test_cli_year_away_month_omitted_reproduces_existing_year_profile(self):
        # Direct helper with empty away_months matches the default 5-arg call exactly.
        rhythm = bl._weekly_rhythms(self.constants, Decimal("0.2"), Decimal(0))["flat"]
        profiles = (self.constants.alkaline, self.constants.nimh)
        seasons = [None] * bl.YEAR_PROFILE_MONTHS
        derating = {"alkaline": (Decimal(0), Decimal(0)), "nimh": (Decimal(0), Decimal(0))}
        default_text = bl._format_year_profile(self.constants, profiles, rhythm, seasons, derating)
        empty_text = bl._format_year_profile(
            self.constants, profiles, rhythm, seasons, derating, away_months=(),
        )
        self.assertEqual(empty_text, default_text)
        self.assertNotIn("Away month", empty_text)
        self.assertNotIn("| Usage |", empty_text)

        # Without --year-profile, --away-month leaves all other outputs unchanged.
        for base_args in (
            (),
            ("--sleep-ma", "0.2", "--profile", "nimh", "--held-button-drain"),
            ("--sleep-ma", "0.2", "--away-days", "14", "--away-days", "30"),
        ):
            with self.subTest(base_args=base_args):
                baseline = run_cli(*base_args)
                with_away = run_cli(*base_args, "--away-month", "8")
                self.assertEqual(baseline.returncode, 0, baseline.stderr)
                self.assertEqual(with_away.returncode, 0, with_away.stderr)
                self.assertEqual(with_away.stdout, baseline.stdout)

    def test_cli_year_away_month_applies_away_pattern_to_stated_month(self):
        base_args = ("--profile", "nimh", "--sleep-ma", "0.2", "--light-presses", "10",
                     "--notifications", "4", "--lock-cycles", "2")
        main_only = run_cli(*base_args)
        year_baseline = run_cli(*base_args, "--year-profile")
        away_month = run_cli(*base_args, "--year-profile", "--away-month", "8")
        duplicate = run_cli(*base_args, "--year-profile", "--away-month", "8", "--away-month", "8")
        for res in (main_only, year_baseline, away_month, duplicate):
            self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(duplicate.stdout, away_month.stdout)

        report, table = away_month.stdout.split("\nYear profile", 1)
        self.assertEqual(report, main_only.stdout)
        self.assertIn("Away month: 8 (timer wakes only: 0 light presses/day", table)
        rows = [line.strip().split(" | ") for line in table.splitlines() if " | " in line]
        self.assertEqual(rows[0], ["Month", "Assumed temperature", "Usage", "Alkaline AA x4", "NiMH AA x5"])

        _, base_table = year_baseline.stdout.split("\nYear profile", 1)
        base_rows = [line.strip().split(" | ") for line in base_table.splitlines() if " | " in line]
        idle, _, moderate, _ = bl._usage_pattern_scenarios(self.constants, Decimal("0.2"), Decimal(0))
        days_per_month = bl.SELF_DISCHARGE_MONTH_DAYS

        for month in range(1, 13):
            row = rows[month]
            self.assertEqual(row[0], str(month))
            self.assertEqual(row[1], "Nominal (20–25 °C)")
            self.assertEqual(row[2], "Away (timer only)" if month == 8 else "Active")
            if month < 8:
                self.assertEqual(row[3:], base_rows[month][2:])

        for col, profile in enumerate((self.constants.alkaline, self.constants.nimh), start=3):
            mod_mah = bl._base_daily_mah(profile, moderate, self.constants)
            idle_mah = bl._base_daily_mah(profile, idle, self.constants)
            low_month = "not reached"
            replace_month = "not reached"
            for month in range(1, 13):
                away_count = 1 if month >= 8 else 0
                consumed = (month - away_count) * days_per_month * mod_mah + away_count * days_per_month * idle_mah
                pct, lv = bl._estimate_from_consumption(profile, consumed, self.constants)
                self.assertEqual(rows[month][col], f"{pct:.2f}%")
                if lv != bl.Level.OK and low_month == "not reached":
                    low_month = str(month)
                if lv == bl.Level.REPLACE and replace_month == "not reached":
                    replace_month = str(month)
            self.assertEqual(rows[13], ["First Low month", "—", "—", rows[13][3], rows[13][4]])
            self.assertEqual(rows[13][col], low_month)
            self.assertEqual(rows[14][col], replace_month)
            # Month 12 total drain matches 360 days of 30 away-days spread evenly (#355).
            spread_wd, _ = bl._year_profile_daily_drains(
                profile, moderate, moderate, idle, days_per_month, self.constants,
            )
            spread_pct = bl.percent_from_consumed_mah(profile, bl.YEAR_PROFILE_DAYS * spread_wd)
            self.assertEqual(rows[12][col], f"{spread_pct:.2f}%")

        # All 12 months away matches timer-only Idle at every month-end.
        all_away_args = [arg for m in range(1, 13) for arg in ("--away-month", str(m))]
        all_away = run_cli("--sleep-ma", "0.2", "--year-profile", *all_away_args)
        self.assertEqual(all_away.returncode, 0, all_away.stderr)
        _, all_table = all_away.stdout.split("\nYear profile", 1)
        self.assertIn("Away months: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12", all_table)
        all_rows = [line.strip().split(" | ") for line in all_table.splitlines() if " | " in line]
        for col, profile in enumerate((self.constants.alkaline, self.constants.nimh), start=3):
            idle_sim = bl.simulate_lifecycle(profile, idle, self.constants)
            for month in range(1, 13):
                self.assertEqual(all_rows[month][2], "Away (timer only)")
                pct = bl.percent_from_consumed_mah(profile, month * days_per_month * idle_sim.ok_daily_mah)
                self.assertEqual(all_rows[month][col], f"{pct:.2f}%")

    def test_cli_year_away_month_composes_rhythm_seasons_self_discharge_and_parsed_costs(self):
        season_args = (
            "--year-profile", "--year-rhythm", "weekend-heavy",
            "--winter-month", "1", "--winter-month", "2", "--winter-month", "12", "--summer-month", "8",
            "--sleep-ma", "0.2", "--divider-drain",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
        )
        baseline = run_cli(*season_args)
        away = run_cli(*season_args, "--away-month", "8")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(away.returncode, 0, away.stderr)
        _, base_table = baseline.stdout.split("\nYear profile", 1)
        _, away_table = away.stdout.split("\nYear profile", 1)
        base_rows = [line.strip().split(" | ") for line in base_table.splitlines() if " | " in line]
        away_rows = [line.strip().split(" | ") for line in away_table.splitlines() if " | " in line]

        # Months 1..7 are identical to the baseline; Month 8 keeps Summer (40 °C) derating with Away usage.
        for month in range(1, 8):
            self.assertEqual(away_rows[month][3:], base_rows[month][2:])
        self.assertEqual(away_rows[8][:3], ["8", "Summer (40 °C)", "Away (timer only)"])

        # Verify exact calendar weekday/weekend preservation across Month 8 and seasonal derating in Month 8.
        divider_ma = bl.divider_standing_drain_ma()
        _, weekday, weekend = bl._weekly_rhythms(self.constants, Decimal("0.2"), divider_ma)["weekend-heavy"]
        away_scenario = bl._away_scenario(weekday)
        profiles = (
            replace(self.constants.alkaline, self_discharge_pct_per_month=Decimal("0.25")),
            replace(self.constants.nimh, self_discharge_pct_per_month=Decimal("1.25")),
        )
        derating_by_profile = {
            "alkaline": {None: Decimal(0), 0: Decimal(20), 40: Decimal(5)},
            "nimh": {None: Decimal(0), 0: Decimal(10), 40: Decimal(3)},
        }
        seasons = [0, 0, None, None, None, None, None, 40, None, None, None, 0]
        for col, profile in enumerate(profiles, start=3):
            wd_mah = bl._base_daily_mah(profile, weekday, self.constants)
            we_mah = bl._base_daily_mah(profile, weekend, self.constants)
            aw_mah = bl._base_daily_mah(profile, away_scenario, self.constants)
            consumed = Decimal(0)
            for month, season in enumerate(seasons, start=1):
                if month == 8:
                    consumed += Decimal(30) * aw_mah
                else:
                    for d in range((month - 1) * 30 + 1, month * 30 + 1):
                        consumed += wd_mah if (d - 1) % 7 < 5 else we_mah
                model_profile = bl._derated_profile(profile, derating_by_profile[profile.key][season])
                pct, _ = bl._estimate_from_consumption(model_profile, consumed, self.constants)
                self.assertEqual(away_rows[month][col], f"{pct:.2f}%")

        # Severe winter derating in Month 1: away in Month 1 avoids Replace crossing in Month 1.
        winter_base = run_cli("--year-profile", "--winter-month", "1", "--derating-nimh-pct-at-0c", "95")
        winter_away = run_cli(
            "--year-profile", "--winter-month", "1", "--derating-nimh-pct-at-0c", "95", "--away-month", "1",
        )
        self.assertEqual(winter_base.returncode, 0, winter_base.stderr)
        self.assertEqual(winter_away.returncode, 0, winter_away.stderr)
        _, wb_table = winter_base.stdout.split("\nYear profile", 1)
        _, wa_table = winter_away.stdout.split("\nYear profile", 1)
        self.assertIn("First Low month | — | not reached | 1", wb_table)
        self.assertIn("First Replace month | — | not reached | 1", wb_table)
        self.assertIn("1 | Winter (0 °C) | Away (timer only) | 98.20% | 62.11%", wa_table)
        self.assertIn("First Low month | — | — | not reached | not reached", wa_table)
        self.assertIn("First Replace month | — | — | not reached | not reached", wa_table)

        # Parsed firmware timer cost = 0 keeps an away month at zero drain cleanly.
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, replacements = re.subn(r"(MAH_PER_TIMER_WAKE\s*=\s*)[\d.]+f", r"\g<1>0.0f", ino)
            self.assertEqual(replacements, 1)
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            zero_timer = run_cli("--root", tmp, "--year-profile", "--away-month", "1")
        self.assertEqual(zero_timer.returncode, 0, zero_timer.stderr)
        _, zt_table = zero_timer.stdout.split("\nYear profile", 1)
        self.assertIn("1 | Nominal (20–25 °C) | Away (timer only) | 100.00% | 100.00%", zt_table)

    def test_cli_year_away_month_rejects_invalid_values(self):
        for bad in ("0", "13", "-1", "1.5", "abc"):
            with self.subTest(bad=bad):
                out = run_cli("--year-profile", f"--away-month={bad}")
                self.assertEqual(out.returncode, 2)
                self.assertIn("error:", out.stderr)
                self.assertEqual(out.stdout, "")

        rhythm = bl._weekly_rhythms(self.constants, Decimal(0), Decimal(0))["flat"]
        profiles = (self.constants.alkaline, self.constants.nimh)
        seasons = [None] * bl.YEAR_PROFILE_MONTHS
        derating = {"alkaline": (Decimal(0), Decimal(0)), "nimh": (Decimal(0), Decimal(0))}
        for bad in (0, 13, -1, True, "1"):
            with self.subTest(direct_bad=bad):
                with self.assertRaises(ValueError):
                    bl._format_year_profile(
                        self.constants, profiles, rhythm, seasons, derating, away_months=(bad,),
                    )

    def test_cli_year_away_days_zero_reproduces_existing_outputs(self):
        for base_args in (
            (),
            ("--year-profile", "--sleep-ma", "0.2", "--profile", "nimh", "--held-button-drain"),
            ("--year-profile", "--year-rhythm", "weekend-heavy", "--winter-month", "1",
             "--summer-month", "8", "--derating-alkaline-pct-at-0c", "20",
             "--alkaline-self-discharge-pct-per-month", "0.25"),
        ):
            with self.subTest(base_args=base_args):
                baseline = run_cli(*base_args)
                zero = run_cli(*base_args, "--away-days", "0", "--away-days", "0.0")
                self.assertEqual(baseline.returncode, 0, baseline.stderr)
                self.assertEqual(zero.returncode, 0, zero.stderr)
                self.assertEqual(zero.stdout, baseline.stdout)

    def test_cli_year_away_days_reports_timing_shifts_next_to_year_profile(self):
        args = ("--profile", "nimh", "--sleep-ma", "0.2", "--light-presses", "10",
                "--notifications", "4", "--lock-cycles", "2", "--year-profile")
        baseline = run_cli(*args)
        away = run_cli(*args, "--away-days", "360", "--away-days", "30",
                       "--away-days", "14", "--away-days", "14.0")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(away.returncode, 0, away.stderr)
        report, table = away.stdout.split("\nYear-profile holiday away period", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("estimates only, from existing assumptions and placeholder event costs", table)
        self.assertIn("timer wakes only", table)
        rows = [line.strip() for line in table.splitlines() if " | " in line]
        self.assertEqual(rows, [
            "Away days/year | Alkaline AA x4 | NiMH AA x5",
            "0 | 158 / 224 (+0 / +0) | 151 / 213 (+0 / +0)",
            "14 | 160 / 226 (+2 / +2) | 152 / 215 (+1 / +2)",
            "30 | 161 / 228 (+3 / +4) | 153 / 217 (+2 / +4)",
            "360 | 201 / 284 (+43 / +60) | 191 / 270 (+40 / +57)",
        ])

        # Verify 0 and 360 away-days match flat moderate and timer-only idle exactly.
        idle, _, moderate, _ = bl._usage_pattern_scenarios(self.constants, Decimal("0.2"), Decimal(0))
        for row_text, scenario in ((rows[1], moderate), (rows[4], idle)):
            expected = [
                f"{res.days_to_low} / {res.days_to_replace}"
                for res in (bl.simulate_lifecycle(p, scenario, self.constants)
                            for p in (self.constants.alkaline, self.constants.nimh))
            ]
            for cell in expected:
                self.assertIn(cell, row_text)

        # Placed immediately after Year profile and before subsequent sections.
        combined = run_cli("--year-profile", "--held-button-drain", "--away-days", "14", "--away-days", "30")
        self.assertEqual(combined.returncode, 0, combined.stderr)
        self.assertLess(combined.stdout.index("\nYear profile"),
                        combined.stdout.index("\nYear-profile holiday away period"))
        self.assertLess(combined.stdout.index("\nYear-profile holiday away period"),
                        combined.stdout.index("\nHeld-button drain"))
        self.assertIn("0 | 429 / 608 (+0 / +0) | 408 / 577 (+0 / +0)", combined.stdout)
        self.assertIn("14 | 439 / 621 (+10 / +13) | 417 / 590 (+9 / +13)", combined.stdout)
        self.assertIn("30 | 451 / 638 (+22 / +30) | 428 / 606 (+20 / +29)", combined.stdout)

    def test_cli_year_away_days_composes_rhythm_seasons_and_parsed_costs(self):
        seasonal = run_cli(
            "--year-profile", "--year-rhythm", "weekend-heavy",
            "--winter-month", "1", "--winter-month", "2", "--winter-month", "12", "--summer-month", "8",
            "--sleep-ma", "0.2",
            "--derating-alkaline-pct-at-0c", "20", "--derating-alkaline-pct-at-40c", "5",
            "--derating-nimh-pct-at-0c", "10", "--derating-nimh-pct-at-40c", "3",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--away-days", "14", "--away-days", "30",
        )
        self.assertEqual(seasonal.returncode, 0, seasonal.stderr)
        _, table = seasonal.stdout.split("\nYear-profile holiday away period", 1)
        self.assertIn("Weekend-heavy: 2 presses/weekday, 8 presses/weekend day", table)
        self.assertIn("0 | 158 / 212 (+0 / +0) | 139 / 196 (+0 / +0)", table)
        self.assertIn("14 | 159 / 213 (+1 / +1) | 139 / 197 (+0 / +1)", table)
        self.assertIn("30 | 160 / 215 (+2 / +3) | 140 / 199 (+1 / +3)", table)

        # Severe winter derating in month 1 with recovery in month 2 catches both month-1
        # crossings (0 away-days) and delaying Replace until year-2 winter day 361 (30 away-days).
        recovery = run_cli(
            "--year-profile", "--winter-month", "1", "--derating-nimh-pct-at-0c", "95",
            "--away-days", "30",
        )
        self.assertEqual(recovery.returncode, 0, recovery.stderr)
        _, rec_table = recovery.stdout.split("\nYear-profile holiday away period", 1)
        self.assertIn("0 | 429 / 608 (+0 / +0) | 21 / 29 (+0 / +0)", rec_table)
        self.assertIn("30 | 451 / 638 (+22 / +30) | 22 / 361 (+1 / +332)", rec_table)

        # Parsed firmware timer cost = 0 makes 360 away-days unbounded cleanly.
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, replacements = re.subn(r"(MAH_PER_TIMER_WAKE\s*=\s*)[\d.]+f", r"\g<1>0.0f", ino)
            self.assertEqual(replacements, 1)
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            unbounded = run_cli("--root", tmp, "--year-profile", "--away-days", "360")
        self.assertEqual(unbounded.returncode, 0, unbounded.stderr)
        self.assertIn(
            "360 | unbounded / unbounded (n/a / n/a) | unbounded / unbounded (n/a / n/a)",
            unbounded.stdout,
        )

    def test_cli_year_away_days_rejects_invalid_values(self):
        for bad in ("-1", "360.1", "361", "NaN", "Infinity", "abc", "1e12"):
            with self.subTest(bad=bad):
                out = run_cli("--year-profile", f"--away-days={bad}")
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID: --away-days", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_cli_held_button_drain_appends_a_what_if_grid(self):
        baseline = run_cli()
        drain = run_cli("--held-button-drain")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(drain.returncode, 0, drain.stderr)
        report, table = drain.stdout.split("\nHeld-button drain", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("what-if for documented limitation #117", table)
        self.assertIn("placeholder light-press cost", table)
        self.assertIn("Low / Replace (days)", table)
        rows = [line.strip() for line in table.splitlines() if " | " in line]
        self.assertEqual(rows, [
            "Extra light-press wake cycles/day | Extra drain (mAh/day) | Alkaline AA x4 | NiMH AA x5",
            "0 | 0 | 429 / 608 | 408 / 577",
            "10 | 4 | 177 / 251 | 168 / 238",
            "60 | 24 | 45 / 64 | 43 / 61",
        ])

    def test_cli_held_button_drain_uses_parsed_cost_and_both_configured_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, replacements = re.subn(r"(MAH_PER_LIGHT_PUSH\s*=\s*)[\d.]+f", r"\g<1>2.0f", ino)
            self.assertEqual(replacements, 1)
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            args = ("--root", tmp, "--profile", "alkaline", "--sleep-ma", "0.2", "--divider-drain-ma", "0.05",
                    "--nimh-self-discharge-pct-per-month", "1.25", "--derating-nimh-pct-at-0c", "20",
                    "--light-presses", "42", "--timer-wakes", "0", "--notifications", "4", "--lock-cycles", "2",
                    "--combined-spread", "--usage-patterns", "--profile-compare", "--weekly-rhythm")
            baseline = run_cli(*args)
            drain = run_cli(*args, "--held-button-drain")

        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(drain.returncode, 0, drain.stderr)
        report, table = drain.stdout.split("\nHeld-button drain", 1)
        self.assertEqual(report, baseline.stdout)
        constants = replace(self.constants, mah_per_light_push=Decimal("2.0"))
        scenario = bl.Scenario("Moderate plus 10 extra", Decimal(14), constants.default_timer_wakes_per_day,
                               Decimal(0), sleep_ma=Decimal("0.2"), divider_drain_ma=Decimal("0.05"))
        nimh = replace(constants.nimh, self_discharge_pct_per_month=Decimal("1.25"))
        days = [bl.simulate_lifecycle(profile, scenario, constants) for profile in (constants.alkaline, nimh)]
        self.assertIn("10 | 20 | " + " | ".join(f"{r.days_to_low} / {r.days_to_replace}" for r in days), table)

    def test_cli_notification_cadence_preserves_the_report_and_shows_day_shifts(self):
        args = ("--usage-patterns", "--weekly-rhythm", "--held-button-drain")
        baseline = run_cli(*args)
        cadence = run_cli(*args, "--notification-cadence")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(cadence.returncode, 0, cadence.stderr)
        report, table = cadence.stdout.split("\nNotification cadence", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("based on placeholder event costs", table)
        self.assertIn("starting on the day the estimator reaches Low", table)
        self.assertIn("Moderate use (4 presses/day, notify off) | 429 / 608 | 408 / 577", report)
        rows = [line.strip() for line in table.splitlines() if " | " in line]
        self.assertEqual(rows, [
            "Assumed attempts/day | Added drain once Low/Replace (mAh/day) | Alkaline AA x4 | NiMH AA x5",
            "0 | 0 | 429 / 608 (+0 / +0) | 408 / 577 (+0 / +0)",
            "1 | 1.5 | 429 / 545 (+0 / -63) | 408 / 518 (+0 / -59)",
            "4 | 6 | 429 / 486 (+0 / -122) | 408 / 462 (+0 / -115)",
            "24 | 36 | 429 / 441 (+0 / -167) | 408 / 420 (+0 / -157)",
        ])

    def test_cli_notification_cadence_uses_parsed_cost_and_both_configured_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, replacements = re.subn(r"(MAH_PER_NOTIFY\s*=\s*)[\d.]+f", r"\g<1>2.0f", ino)
            self.assertEqual(replacements, 1)
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            result = run_cli("--root", tmp, "--profile", "alkaline", "--sleep-ma", "0.2",
                             "--divider-drain-ma", "0.05", "--nimh-self-discharge-pct-per-month", "1.25",
                             "--light-presses", "0", "--timer-wakes", "0", "--notifications", "5",
                             "--notification-cadence")

        self.assertEqual(result.returncode, 0, result.stderr)
        _, table = result.stdout.split("\nNotification cadence", 1)
        self.assertIn("Each assumed attempt adds 2 mAh", table)
        self.assertIn("0 | 0 | 137 / 194 (+0 / +0) | 119 / 169 (+0 / +0)", table)
        self.assertIn("24 | 48 | 137 / 145 (+0 / -49) | 119 / 127 (+0 / -42)", table)

    def test_divider_ratio_error_reports_voltage_and_day_shifts(self):
        args = ("--light-presses", "4", "--sleep-ma", "0.2")
        option = "--divider-ratio-error-pct"
        baseline = run_cli(*args)
        zero = run_cli(*args, option, "0")
        sweep = run_cli(*args, option, "-5", option, "-2", option, "+2", option, "+5")
        for result in (baseline, zero, sweep):
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(zero.stdout, baseline.stdout)
        report, table = sweep.stdout.split("\nDivider-ratio error sensitivity", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("analysis assumptions", table)
        self.assertIn("| -5% | -2% | 0% | +2% | +5%", table)
        self.assertIn("NiMH AA x5 | 6.0 | 56.6% (+30.6 pp) | 37.2% (+11.2 pp) | 26.0% (+0.0 pp) "
                      "| 17.1% (-8.9 pp) | 9.1% (-16.9 pp)", table)
        self.assertIn("Custom scenario | Alkaline AA x4 | 158 / 224 (+0 / +0) | 158 / 224 (+0 / +0) "
                      "| 158 / 224 (+0 / +0) | 140 / 214 (-18 / -10) | 113 / 195 (-45 / -29)", table)
        self.assertIn("Custom scenario | NiMH AA x5 | 151 / 213 (+0 / +0) | 151 / 213 (+0 / +0) "
                      "| 151 / 213 (+0 / +0) | 120 / 193 (-31 / -20) | 74 / 154 (-77 / -59)", table)

    def test_divider_ratio_error_with_no_daily_drain(self):
        result = run_cli("--profile", "alkaline", "--timer-wakes", "0",
                         "--divider-ratio-error-pct", "20", "--divider-ratio-error-pct", "40")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Custom scenario | Alkaline AA x4 | unbounded / unbounded (n/a / n/a) "
                      "| 1 / unbounded (n/a / n/a) | 1 / 1 (n/a / n/a)", result.stdout)

    def test_divider_ratio_error_rejects_invalid_percentages(self):
        for bad in ("-101", "-100", "NaN", "Infinity", "abc", "1e12"):
            with self.subTest(bad=bad):
                out = run_cli(f"--divider-ratio-error-pct={bad}")
                self.assertEqual(out.returncode, 2, out.stderr)
                self.assertIn("INVALID: --divider-ratio-error-pct", out.stderr)

    def test_nominal_resistor_inputs_preserve_report_exactly(self):
        nominal = ("--divider-top-ohm", "120000.000", "--divider-bottom-ohm", "1e5")
        for options in (
            (),
            ("--sleep-ma", "0.2", "--divider-drain", "--combined-spread", "--year-profile",
             "--divider-ratio-error-pct", "-2", "--divider-ratio-error-pct", "5"),
            ("--sleep-ma", "0.01", "--divider-drain-ma", "0"),
            ("--sleep-ma", "0.2", "--divider-drain-ma", "0.05"),
        ):
            with self.subTest(options=options):
                baseline = run_cli(*options)
                explicit = run_cli(*options, *nominal)
                self.assertEqual(baseline.returncode, 0, baseline.stderr)
                self.assertEqual(explicit.returncode, 0, explicit.stderr)
                self.assertEqual(explicit.stdout, baseline.stdout)

    def test_resistor_pair_recomputes_drain_and_ratio_sensitivity(self):
        args = ("--divider-top-ohm", "131000", "--divider-bottom-ohm", "100000",
                "--light-presses", "4", "--sleep-ma", "0.2")
        result = run_cli(*args, "--divider-drain", "--combined-spread", "--divider-ratio-error-pct", "-2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("131k+100k = 231k, ratio 2.31, error +5% vs. 2.20", result.stdout)
        self.assertIn("0.0259740 mA | 0.623377 mAh/day included separately", result.stdout)
        self.assertIn("0.2 | 5.423377 | 146 / 207 | 139 / 197", result.stdout)
        self.assertIn("Adverse uses 1.0 mA board sleep plus 0.0259740 mA", result.stdout)
        self.assertIn("| -2% | 0% | +5% (resistor pair)", result.stdout)
        self.assertIn("NiMH AA x5 | 6.0 | 37.2% (+11.2 pp) | 26.0% (+0.0 pp) | 9.1% (-16.9 pp)",
                      result.stdout)
        self.assertIn("Custom scenario | NiMH AA x5 | 139 / 197 (+0 / +0) | 139 / 197 (+0 / +0) "
                      "| 68 / 142 (-71 / -55)", result.stdout)

        total_sleep = run_cli(*args)
        self.assertEqual(total_sleep.returncode, 0, total_sleep.stderr)
        self.assertIn("Standing sleep drain: 0.2 mA (4.8 mAh/day)", total_sleep.stdout)
        self.assertIn("0.0259740 mA | 0.623377 mAh/day excluded", total_sleep.stdout)
        self.assertIn("total 0.2 mA (4.8 mAh/day)", total_sleep.stdout)
        override = run_cli(*args, "--divider-drain", "--divider-drain-ma", "0.05")
        self.assertEqual(override.returncode, 0, override.stderr)
        self.assertIn("0.0259740 mA | 0.623377 mAh/day overridden", override.stdout)
        self.assertIn("0.05 mA | 1.2 mAh/day included separately", override.stdout)

    def test_scaled_resistors_change_drain_with_zero_ratio_error(self):
        result = run_cli("--divider-top-ohm", "60000", "--divider-bottom-ohm", "50000", "--divider-drain")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("60k+50k = 110k, ratio 2.2, error +0% vs. 2.20", result.stdout)
        self.assertIn("0.0545455 mA | 1.30909 mAh/day included separately", result.stdout)
        self.assertNotIn("Divider-ratio error sensitivity", result.stdout)

    def test_resistor_inputs_require_two_positive_finite_values(self):
        for option in ("--divider-top-ohm", "--divider-bottom-ohm"):
            missing = run_cli(option, "100000")
            self.assertEqual(missing.returncode, 2)
            self.assertIn("must be supplied together", missing.stderr)
            for bad in ("0", "-1", "NaN", "Infinity", "abc", "1e12"):
                with self.subTest(option=option, bad=bad):
                    other = "--divider-bottom-ohm" if option == "--divider-top-ohm" else "--divider-top-ohm"
                    result = run_cli(f"{option}={bad}", other, "100000")
                    self.assertEqual(result.returncode, 2)
                    self.assertIn(f"INVALID: {option}", result.stderr)
                    self.assertEqual(result.stdout, "")

    def test_load_collapse_threshold_defaults_preserve_existing_report(self):
        args = ("--profile", "nimh", "--sleep-ma", "0.2", "--divider-drain",
                "--nimh-self-discharge-pct-per-month", "1.25", "--derating-nimh-pct-at-0c", "10",
                "--divider-ratio-error-pct", "2", "--profile-compare")
        baseline = run_cli(*args)
        explicit_default = run_cli(*args, "--load-collapse-threshold-v", "1.00")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(explicit_default.returncode, 0, explicit_default.stderr)
        self.assertEqual(explicit_default.stdout, baseline.stdout)

    def test_load_collapse_threshold_reports_voltage_and_day_shifts_for_both_profiles(self):
        args = ("--profile", "nimh", "--light-presses", "4", "--sleep-ma", "0.2")
        option = "--load-collapse-threshold-v"
        baseline = run_cli(*args)
        sweep = run_cli(*args, option, "1.10", option, "0.90", option, "1.00")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(sweep.returncode, 0, sweep.stderr)
        report, table = sweep.stdout.split("\nLoad-collapse threshold sensitivity", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("analysis assumptions", table)
        self.assertIn("Assumed drop under load: 0.15 V/cell", table)
        self.assertIn("0.90 V/cell (assumed) | 1.00 V/cell (assumed) | 1.10 V/cell (assumed)", table)
        self.assertIn("Alkaline AA x4 | 4.5 | 0.975 | 4.5% (+4.5 pp) | 0.0% (+0.0 pp) | 0.0% (+0.0 pp)", table)
        self.assertIn("Alkaline AA x4 | 5.0 | 1.10 | 20.0% (+0.0 pp) | 20.0% (+0.0 pp) | 20.0% (+0.0 pp)", table)
        self.assertIn("NiMH AA x5 | 6.0 | 1.05 | 26.0% (+0.0 pp) | 26.0% (+0.0 pp) | 0.0% (-26.0 pp)", table)
        self.assertIn("Custom scenario | Alkaline AA x4 | 158 / 224 (+0 / +0) | 158 / 224 (+0 / +0) "
                      "| 158 / 211 (+0 / -13)", table)
        self.assertIn("Custom scenario | NiMH AA x5 | 151 / 213 (+0 / +0) | 151 / 213 (+0 / +0) "
                      "| 126 / 126 (-25 / -87)", table)

    def test_load_collapse_threshold_with_no_daily_drain(self):
        sweep = run_cli("--timer-wakes", "0", "--load-collapse-threshold-v", "1.40")
        self.assertEqual(sweep.returncode, 0, sweep.stderr)
        self.assertIn("Custom scenario | Alkaline AA x4 | unbounded / unbounded (n/a / n/a) "
                      "| unbounded / unbounded (n/a / n/a)", sweep.stdout)
        self.assertIn("Custom scenario | NiMH AA x5 | unbounded / unbounded (n/a / n/a) "
                      "| 1 / 1 (n/a / n/a)", sweep.stdout)

    def test_load_collapse_threshold_rejects_invalid_voltages(self):
        for bad in ("-0.1", "NaN", "Infinity", "abc", "1e12"):
            with self.subTest(bad=bad):
                out = run_cli(f"--load-collapse-threshold-v={bad}")
                self.assertEqual(out.returncode, 2, out.stderr)
                self.assertIn("INVALID: --load-collapse-threshold-v", out.stderr)

    def test_timer_wake_duration_helpers_derive_from_placeholder_cost(self):
        self.assertEqual(bl.timer_wake_derived_current_ma(self.constants), Decimal("108"))
        self.assertEqual(bl.timer_wake_charge_mah(self.constants, 0), Decimal("0"))
        self.assertEqual(bl.timer_wake_charge_mah(self.constants, 1), Decimal("0.03"))
        self.assertEqual(bl.timer_wake_charge_mah(self.constants, 5), Decimal("0.15"))
        self.assertEqual(bl.timer_wake_charge_mah(self.constants, 10), self.constants.mah_per_timer_wake)
        self.assertEqual(bl.timer_wake_charge_mah(self.constants, 20), Decimal("0.6"))
        doubled = replace(self.constants, mah_per_timer_wake=Decimal("0.6"))
        self.assertEqual(bl.timer_wake_derived_current_ma(doubled), Decimal("216"))
        self.assertEqual(bl.timer_wake_charge_mah(doubled, 5), Decimal("0.3"))
        for bad in (Decimal("-1"), Decimal("86401"), Decimal("NaN"), Decimal("Infinity")):
            with self.assertRaises(ValueError):
                bl.timer_wake_charge_mah(self.constants, bad)

    def test_timer_wake_duration_reports_shares_and_day_shifts(self):
        args = ("--light-presses", "4", "--sleep-ma", "0.2")
        option = "--timer-wake-duration-s"
        baseline = run_cli(*args)
        sweep = run_cli(*args, option, "20", option, "1", option, "10.0", option, "5", option, "5")
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.assertEqual(sweep.returncode, 0, sweep.stderr)
        report, table = sweep.stdout.split("\nTimer wake duration sensitivity", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("analysis assumptions", table)
        self.assertIn("derived average wake current: 108 mA = 0.3 mAh / (10 s / 3600 s/h); not a measurement", table)
        self.assertIn("assumed wake charge = 0.3 mAh × (d / 10 s)", table)
        self.assertIn("1 s (assumed) | 5 s (assumed) | 10 s (baseline) | 20 s (assumed)", table)
        self.assertIn("Assumed wake charge (mAh/wake) | | 0.03 | 0.15 | 0.3 | 0.6", table)
        self.assertIn("Timer wake drain (mAh/day) | | 0.12 | 0.6 | 1.2 | 2.4", table)
        self.assertIn("0.1 | 2.4 | 4.8% / 95.2% | 20.0% / 80.0% | 33.3% / 66.7% | 50.0% / 50.0%", table)
        self.assertIn("0.2 | 4.8 | 2.4% / 97.6% | 11.1% / 88.9% | 20.0% / 80.0% | 33.3% / 66.7%", table)
        self.assertIn("0.5 | 12 | 1.0% / 99.0% | 4.8% / 95.2% | 9.1% / 90.9% | 16.7% / 83.3%", table)
        self.assertIn("1.0 | 24 | 0.5% / 99.5% | 2.4% / 97.6% | 4.8% / 95.2% | 9.1% / 90.9%", table)
        self.assertIn("Custom scenario | Alkaline AA x4 | 6.52 (1.8%) | 7 (8.6%) | 7.6 (15.8%) | 8.8 (27.3%)", table)
        self.assertIn("Custom scenario | Alkaline AA x4 | 185 / 261 (+27 / +37) | 172 / 243 (+14 / +19) "
                      "| 158 / 224 (+0 / +0) | 137 / 194 (-21 / -30)", table)
        self.assertIn("Custom scenario | NiMH AA x5 | 175 / 248 (+24 / +35) | 163 / 231 (+12 / +18) "
                      "| 151 / 213 (+0 / +0) | 130 / 184 (-21 / -29)", table)

    def test_timer_wake_duration_with_divider_custom_sleep_and_parsed_cost(self):
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            changed_ino, replacements = re.subn(r"(MAH_PER_TIMER_WAKE\s*=\s*)[\d.]+f", r"\g<1>0.6f", ino)
            self.assertEqual(replacements, 1)
            (fw / "door_lock.ino").write_text(changed_ino, encoding="utf-8")
            args = ("--root", tmp, "--profile", "alkaline", "--light-presses", "0", "--sleep-ma", "0.35",
                    "--divider-drain", "--timer-wake-duration-s", "5")
            result = run_cli(*args)

        self.assertEqual(result.returncode, 0, result.stderr)
        _, table = result.stdout.split("\nTimer wake duration sensitivity", 1)
        self.assertIn("derived average wake current: 216 mA = 0.6 mAh / (10 s / 3600 s/h); not a measurement", table)
        self.assertIn("Board sleep input (mA) | Total standing drain incl. divider (mAh/day) | "
                      "5 s (assumed) | 10 s (baseline)", table)
        self.assertIn("Assumed wake charge (mAh/wake) | | 0.3 | 0.6", table)
        self.assertIn("Timer wake drain (mAh/day) | | 1.2 | 2.4", table)
        self.assertIn("0.35 | 9.054545 | 11.7% / 88.3% | 21.0% / 79.0%", table)
        self.assertNotIn("NiMH AA x5", table)

    def test_timer_wake_duration_handles_zero_drain_and_zero_duration(self):
        result = run_cli("--profile", "alkaline", "--light-presses", "0", "--timer-wakes", "4",
                         "--sleep-ma", "0", "--timer-wake-duration-s", "0")
        self.assertEqual(result.returncode, 0, result.stderr)
        _, table = result.stdout.split("\nTimer wake duration sensitivity", 1)
        self.assertIn("    0 | 0 | n/a | 100.0% / 0.0%", table)
        self.assertIn("0.2 | 4.8 | 0.0% / 100.0% | 20.0% / 80.0%", table)
        self.assertIn("Custom scenario | Alkaline AA x4 | 0 (n/a) | 1.2 (100.0%)", table)
        self.assertIn("Custom scenario | Alkaline AA x4 | unbounded / unbounded (n/a / n/a) "
                      "| 1001 / 1417 (+0 / +0)", table)

        zero_wakes = run_cli("--profile", "alkaline", "--light-presses", "0", "--timer-wakes", "0",
                             "--timer-wake-duration-s", "5")
        self.assertEqual(zero_wakes.returncode, 0, zero_wakes.stderr)
        _, zero_table = zero_wakes.stdout.split("\nTimer wake duration sensitivity", 1)
        self.assertIn("at 0 timer wakes/day", zero_table)
        self.assertNotIn("    0 | 0 |", zero_table)
        self.assertIn("0.2 | 4.8 | 0.0% / 100.0% | 0.0% / 100.0%", zero_table)
        self.assertIn("Custom scenario | Alkaline AA x4 | 0 (n/a) | 0 (n/a)", zero_table)

    def test_timer_wake_duration_rejects_invalid_values(self):
        for bad in ("-0.1", "86401", "NaN", "Infinity", "abc", "1e12"):
            with self.subTest(bad=bad):
                out = run_cli(f"--timer-wake-duration-s={bad}")
                self.assertEqual(out.returncode, 2, out.stderr)
                self.assertIn("INVALID: --timer-wake-duration-s", out.stderr)

    def test_storage_period_reports_both_profiles_alongside_existing_views(self):
        args = ("--profile", "nimh", "--year-profile", "--sleep-ma", "0.2", "--light-presses", "4",
                "--notifications", "24", "--lock-cycles", "2", "--derating-nimh-pct-at-0c", "10",
                "--alkaline-self-discharge-pct-per-month", "0.25", "--nimh-self-discharge-pct-per-month", "1.25")
        baseline = run_cli(*args)
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        zero = run_cli(*args, "--storage-months", "0")
        self.assertEqual(zero.returncode, 0, zero.stderr)
        self.assertEqual(zero.stdout, baseline.stdout)

        result = run_cli(*args, "--storage-months", "12", "--storage-months", "0",
                         "--storage-months", "6", "--storage-months", "3", "--storage-months", "3.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        report, storage = result.stdout.split("\nStorage period", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("estimates from assumptions", storage)
        self.assertIn("0.0272727 mA", storage)
        self.assertIn("Alkaline AA x4 (0.25%/month) | NiMH AA x5 (1.25%/month)", storage)
        self.assertEqual([line.strip() for line in storage.splitlines() if "% |" in line], [
            "0 | 100.00% | 100.00%",
            "3 | 96.30% | 93.15%",
            "6 | 92.61% | 86.30%",
            "12 | 85.22% | 72.60%",
        ])

    def test_storage_period_uses_divider_inputs_and_clamps_depleted_packs(self):
        result = run_cli("--storage-months", "0.5", "--storage-months", "100",
                         "--divider-top-ohm", "110000", "--divider-bottom-ohm", "90000")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("0.03 mA", result.stdout.split("\nStorage period", 1)[1])
        self.assertIn("0.5 | 99.46% | 99.43%", result.stdout)
        self.assertIn("100 | 0.00% | 0.00%", result.stdout)

        for current, expected in (("0.05", "98.20% | 98.11%"), ("0", "100.00% | 100.00%")):
            with self.subTest(current=current):
                result = run_cli("--storage-months", "1", "--divider-drain", "--divider-drain-ma", current)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"1 | {expected}", result.stdout)

    def test_storage_period_rejects_invalid_months(self):
        for bad in ("-1", "NaN", "Infinity", "abc", "1e12"):
            with self.subTest(bad=bad):
                result = run_cli(f"--storage-months={bad}")
                self.assertEqual(result.returncode, 2)
                self.assertIn("INVALID: --storage-months", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_simulate_lifecycle_start_charge_pct_offsets_initial_consumption(self):
        _, _, moderate, _ = bl._usage_pattern_scenarios(self.constants, Decimal("0.2"), Decimal(0))
        for profile in (self.constants.alkaline, self.constants.nimh):
            base = bl.simulate_lifecycle(profile, moderate, self.constants)
            self.assertEqual(bl.simulate_lifecycle(profile, moderate, self.constants, start_charge_pct=100), base)
            self.assertEqual(
                bl.simulate_lifecycle(profile, moderate, self.constants, start_charge_pct=Decimal("100.0")),
                base,
            )

        alk_95 = bl.simulate_lifecycle(self.constants.alkaline, moderate, self.constants, start_charge_pct=95)
        self.assertEqual((alk_95.days_to_low, alk_95.days_to_replace), (145, 211))
        self.assertEqual(alk_95.consumed_at_low, Decimal("100") + Decimal(145) * Decimal("7.6"))
        self.assertEqual(alk_95.consumed_at_replace, Decimal("100") + Decimal(211) * Decimal("7.6"))

        nimh_90 = bl.simulate_lifecycle(self.constants.nimh, moderate, self.constants, start_charge_pct=90)
        self.assertEqual((nimh_90.days_to_low, nimh_90.days_to_replace), (126, 188))
        self.assertEqual(nimh_90.consumed_at_low, Decimal("190") + Decimal(126) * Decimal("7.6"))
        self.assertEqual(nimh_90.consumed_at_replace, Decimal("190") + Decimal(188) * Decimal("7.6"))

        # Exact threshold and already-crossed starting charges.
        alk_40 = bl.simulate_lifecycle(self.constants.alkaline, moderate, self.constants, start_charge_pct=40)
        self.assertEqual((alk_40.days_to_low, alk_40.days_to_replace), (1, 66))
        alk_39 = bl.simulate_lifecycle(self.constants.alkaline, moderate, self.constants, start_charge_pct=39)
        self.assertEqual((alk_39.days_to_low, alk_39.days_to_replace), (0, 64))
        self.assertEqual(alk_39.consumed_at_low, Decimal("1220"))
        self.assertEqual(alk_39.percent_at_low, Decimal("39"))
        alk_15 = bl.simulate_lifecycle(self.constants.alkaline, moderate, self.constants, start_charge_pct=15)
        self.assertEqual((alk_15.days_to_low, alk_15.days_to_replace), (0, 1))
        alk_14 = bl.simulate_lifecycle(self.constants.alkaline, moderate, self.constants, start_charge_pct=14)
        self.assertEqual((alk_14.days_to_low, alk_14.days_to_replace), (0, 0))
        alk_0 = bl.simulate_lifecycle(self.constants.alkaline, moderate, self.constants, start_charge_pct=0)
        self.assertEqual((alk_0.days_to_low, alk_0.days_to_replace), (0, 0))

        # Already Low with notifications applies Low notifications starting on day 1.
        with_notify = replace(moderate, notifications_per_day=Decimal(1))
        alk_39_notify = bl.simulate_lifecycle(self.constants.alkaline, with_notify, self.constants, start_charge_pct=39)
        self.assertEqual((alk_39_notify.days_to_low, alk_39_notify.days_to_replace), (0, 53))

        # Zero daily drain handles OK, already-Low, and already-Replace starting charges cleanly.
        zero_drain = bl.Scenario("Zero", Decimal(0), Decimal(0), Decimal(0))
        self.assertEqual(
            (lambda r: (r.days_to_low, r.days_to_replace))(
                bl.simulate_lifecycle(self.constants.alkaline, zero_drain, self.constants, start_charge_pct=95)
            ),
            (None, None),
        )
        self.assertEqual(
            (lambda r: (r.days_to_low, r.days_to_replace))(
                bl.simulate_lifecycle(self.constants.alkaline, zero_drain, self.constants, start_charge_pct=39)
            ),
            (0, None),
        )
        self.assertEqual(
            (lambda r: (r.days_to_low, r.days_to_replace))(
                bl.simulate_lifecycle(self.constants.alkaline, zero_drain, self.constants, start_charge_pct=10)
            ),
            (0, 0),
        )

        for bad in (Decimal("-0.1"), Decimal("100.1"), Decimal("NaN"), Decimal("Infinity")):
            with self.assertRaises(ValueError):
                bl.simulate_lifecycle(self.constants.alkaline, moderate, self.constants, start_charge_pct=bad)

    def test_start_charge_pct_reports_moderate_usage_for_both_profiles(self):
        args = ("--profile", "nimh", "--sleep-ma", "0.2",
                "--alkaline-self-discharge-pct-per-month", "0",
                "--nimh-self-discharge-pct-per-month", "0")
        baseline = run_cli(*args)
        self.assertEqual(baseline.returncode, 0, baseline.stderr)

        # 100%-only requests reproduce existing outputs byte-for-byte.
        for hundred_flags in (("--start-charge-pct", "100"), ("--start-charge-pct", "100", "--start-charge-pct", "100.0")):
            with self.subTest(hundred_flags=hundred_flags):
                same = run_cli(*args, *hundred_flags)
                self.assertEqual(same.returncode, 0, same.stderr)
                self.assertEqual(same.stdout, baseline.stdout)

        # Unsorted/duplicate inputs are deduplicated descending from 100%, showing both profiles.
        result = run_cli(*args, "--start-charge-pct", "90", "--start-charge-pct", "95.0",
                         "--start-charge-pct", "95", "--start-charge-pct", "100")
        self.assertEqual(result.returncode, 0, result.stderr)
        report, table = result.stdout.split("\nStarting charge at installation", 1)
        self.assertEqual(report, baseline.stdout)
        self.assertIn("estimates only, from existing assumptions", table)
        self.assertIn("Moderate use: 4 light presses/day, 4 timer wakes/day from firmware", table)
        self.assertIn("Starting charge (%) | Alkaline AA x4 | NiMH AA x5", table)
        rows = [line.strip() for line in table.splitlines() if "% |" in line]
        self.assertEqual(rows, [
            "100% | 158 / 224 (+0 / +0) | 151 / 213 (+0 / +0)",
            "95% | 145 / 211 (-13 / -13) | 138 / 201 (-13 / -12)",
            "90% | 132 / 198 (-26 / -26) | 126 / 188 (-25 / -25)",
        ])

        # Verify 100% row matches direct moderate-use simulation and composes with divider/self-discharge/storage.
        composed = run_cli(
            "--sleep-ma", "0.2", "--divider-drain",
            "--alkaline-self-discharge-pct-per-month", "0.25",
            "--nimh-self-discharge-pct-per-month", "1.25",
            "--storage-months", "3",
            "--start-charge-pct", "95", "--start-charge-pct", "90",
        )
        self.assertEqual(composed.returncode, 0, composed.stderr)
        self.assertLess(composed.stdout.index("\nStorage period"),
                        composed.stdout.index("\nStarting charge at installation"))
        _, composed_table = composed.stdout.split("\nStarting charge at installation", 1)
        alk_sd = replace(self.constants.alkaline, self_discharge_pct_per_month=Decimal("0.25"))
        nimh_sd = replace(self.constants.nimh, self_discharge_pct_per_month=Decimal("1.25"))
        _, _, mod_div, _ = bl._usage_pattern_scenarios(
            self.constants, Decimal("0.2"), bl.divider_standing_drain_ma(),
        )
        expected_100 = "100% | " + " | ".join(
            f"{r.days_to_low} / {r.days_to_replace} (+0 / +0)"
            for r in (bl.simulate_lifecycle(p, mod_div, self.constants) for p in (alk_sd, nimh_sd))
        )
        self.assertIn(expected_100, composed_table)

    def test_start_charge_pct_handles_thresholds_and_zero_drain(self):
        result = run_cli(
            "--start-charge-pct", "40", "--start-charge-pct", "39",
            "--start-charge-pct", "15", "--start-charge-pct", "14", "--start-charge-pct", "0",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        _, table = result.stdout.split("\nStarting charge at installation", 1)
        self.assertIn("Day 0 means the estimator reports that level or a more severe level at installation.", table)
        rows = [line.strip() for line in table.splitlines() if "% |" in line]
        self.assertEqual(rows, [
            "100% | 429 / 608 (+0 / +0) | 408 / 577 (+0 / +0)",
            "40% | 1 / 179 (-428 / -429) | 1 / 170 (-407 / -407)",
            "39% | 0 / 172 (-429 / -436) | 0 / 163 (-408 / -414)",
            "15% | 0 / 1 (-429 / -607) | 0 / 1 (-408 / -576)",
            "14% | 0 / 0 (-429 / -608) | 0 / 0 (-408 / -577)",
            "0% | 0 / 0 (-429 / -608) | 0 / 0 (-408 / -577)",
        ])

        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp, "firmware")
            fw.mkdir()
            (fw / "battery_estimator.h").write_bytes((ROOT_DIR / "firmware/battery_estimator.h").read_bytes())
            ino = (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8")
            ino, n1 = re.subn(r"(MAH_PER_LIGHT_PUSH\s*=\s*)[\d.]+f", r"\g<1>0.0f", ino)
            ino, n2 = re.subn(r"(MAH_PER_TIMER_WAKE\s*=\s*)[\d.]+f", r"\g<1>0.0f", ino)
            self.assertEqual((n1, n2), (1, 1))
            (fw / "door_lock.ino").write_text(ino, encoding="utf-8")
            zero = run_cli("--root", tmp, "--start-charge-pct", "95",
                           "--start-charge-pct", "39", "--start-charge-pct", "10")
        self.assertEqual(zero.returncode, 0, zero.stderr)
        _, zero_table = zero.stdout.split("\nStarting charge at installation", 1)
        zero_rows = [line.strip() for line in zero_table.splitlines() if "% |" in line]
        self.assertEqual(zero_rows, [
            "100% | unbounded / unbounded (n/a / n/a) | unbounded / unbounded (n/a / n/a)",
            "95% | unbounded / unbounded (n/a / n/a) | unbounded / unbounded (n/a / n/a)",
            "39% | 0 / unbounded (n/a / n/a) | 0 / unbounded (n/a / n/a)",
            "10% | 0 / 0 (n/a / n/a) | 0 / 0 (n/a / n/a)",
        ])

    def test_start_charge_pct_rejects_invalid_values(self):
        for bad in ("-1", "100.1", "101", "NaN", "Infinity", "abc", "1e12"):
            with self.subTest(bad=bad):
                result = run_cli(f"--start-charge-pct={bad}")
                self.assertEqual(result.returncode, 2)
                self.assertIn("INVALID: --start-charge-pct", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_temperature_derating_rejects_invalid_percentages(self):
        for bad in ("-1", "100", "100.1", "NaN", "Infinity", "abc"):
            with self.subTest(bad=bad):
                option = "--derating-alkaline-pct-at-40c"
                out = run_cli(f"{option}={bad}")
                self.assertEqual(out.returncode, 2, out.stderr)
                self.assertIn(f"INVALID: {option}", out.stderr)

    def test_cli_invalid_inputs_and_corrupt_root(self):
        for opt in ("--sleep-ma", "--divider-drain-ma", "--light-presses", "--timer-wakes", "--notifications", "--lock-cycles"):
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

            # The nominal resistance estimate is independent of firmware ADC calibration.
            calibrated_ino, replacements = re.subn(
                r"(DIVIDER_RATIO\s*=\s*)[\d.]+f", r"\g<1>2.30f",
                (ROOT_DIR / "firmware/door_lock.ino").read_text(encoding="utf-8"), count=1,
            )
            self.assertEqual(replacements, 1)
            (fw / "door_lock.ino").write_text(calibrated_ino, encoding="utf-8")
            for flags in ((), ("--divider-drain-ma", "0"), ("--divider-drain",)):
                calibrated = run_cli("--root", tmp, *flags)
                baseline = run_cli(*flags)
                self.assertEqual(calibrated.returncode, 0, calibrated.stderr)
                self.assertEqual(baseline.returncode, 0, baseline.stderr)
                self.assertEqual(calibrated.stdout, baseline.stdout)

    def test_cli_profile_compare_load_collapse_threshold_default_outputs_unchanged(self):
        # Omitting the option reproduces the default comparison, and without --profile-compare
        # the option leaves every other output byte-identical.
        for extra in ((), ("--compare-usage-pattern", "moderate", "--compare-temperature", "winter")):
            base = run_cli("--profile-compare", *extra)
            self.assertEqual(base.returncode, 0, base.stderr)
            self.assertNotIn("Load-collapse thresholds compared", base.stdout)
            self.assertNotIn("Load-collapse threshold (V/cell)", base.stdout)
            nominal = run_cli("--profile-compare", *extra, "--compare-load-collapse-threshold-v",
                              str(self.constants.load_cell_min_v))
            self.assertEqual(nominal.stdout, base.stdout)
        plain = run_cli("--usage-patterns")
        with_opt = run_cli("--usage-patterns", "--compare-load-collapse-threshold-v", "3.2")
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertEqual(with_opt.stdout, plain.stdout)

    def test_cli_profile_compare_load_collapse_threshold_rows_match_simulation(self):
        result = run_cli(
            "--profile-compare",
            "--compare-usage-pattern", "moderate",
            "--compare-temperature", "nominal",
            "--compare-load-collapse-threshold-v", "3.2",
            "--compare-load-collapse-threshold-v", "0.9",
            "--compare-load-collapse-threshold-v", "3.20",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Load-collapse thresholds compared: none (default, count only), 0.9 V/cell, 3.2 V/cell.",
                      result.stdout)
        default = run_cli("--profile-compare", "--compare-usage-pattern", "moderate",
                          "--compare-temperature", "nominal")
        scenario_name = "Moderate use (4 presses/day, notify off)"
        none_row = next(line for line in default.stdout.splitlines()
                        if line.strip().startswith(scenario_name + " | Nominal"))
        _, rest = none_row.split(" | Nominal", 1)
        self.assertIn(f"{scenario_name} | none | Nominal{rest}", result.stdout)
        profiles = (self.constants.alkaline, self.constants.nimh)
        for threshold in ("0.9", "3.2"):
            row = next(line for line in result.stdout.splitlines()
                       if line.strip().startswith(f"{scenario_name} | {threshold} | Nominal"))
            cells = row.strip().split(" | ")[-2:]
            scenario = bl.Scenario(scenario_name, Decimal(4), Decimal(4), Decimal(0))
            expected = [
                bl._format_transition_days(bl.simulate_lifecycle(
                    profile, scenario, self.constants, load_collapse_threshold_v=Decimal(threshold)))
                for profile in profiles
            ]
            self.assertEqual(cells, expected)
        self.assertIn("Load-collapse threshold (V/cell) | Temperature", result.stdout)

    def test_cli_profile_compare_load_collapse_threshold_combines_and_validates(self):
        combined = run_cli(
            "--profile-compare",
            "--compare-usage-pattern", "moderate",
            "--compare-sleep-ma", "0.2",
            "--compare-timer-wake-duration-s", "20",
            "--compare-storage-months", "6",
            "--compare-load-collapse-threshold-v", "3.2",
        )
        self.assertEqual(combined.returncode, 0, combined.stderr)
        self.assertIn("timer wake durations", combined.stdout)
        self.assertIn("load-collapse thresholds", combined.stdout)
        for bad in ("-1", "abc", "nan"):
            failed = run_cli("--profile-compare", "--compare-load-collapse-threshold-v", bad)
            self.assertNotEqual(failed.returncode, 0)
        derating = {"alkaline": (Decimal(20), Decimal(5)), "nimh": (Decimal(10), Decimal(3))}
        for bad in ("-1", "nan"):
            with self.assertRaises(ValueError):
                bl._format_profile_comparison(
                    bl.default_scenarios(self.constants), self.constants,
                    (self.constants.alkaline, self.constants.nimh), derating,
                    compare_load_collapse_threshold_v=[bad],
                )
        # Direct helper: empty or omitted matches the default output.
        scenarios = bl.default_scenarios(self.constants)
        args = (scenarios, self.constants, (self.constants.alkaline, self.constants.nimh), derating)
        self.assertEqual(
            bl._format_profile_comparison(*args, compare_load_collapse_threshold_v=()),
            bl._format_profile_comparison(*args),
        )


    def test_cli_profile_compare_divider_resistors_default_outputs_unchanged(self):
        for extra in ((), ("--compare-usage-pattern", "moderate", "--compare-temperature", "winter"),
                      ("--divider-drain",)):
            base = run_cli("--profile-compare", *extra)
            self.assertEqual(base.returncode, 0, base.stderr)
            self.assertNotIn("Divider resistor pairs compared", base.stdout)
            nominal = run_cli("--profile-compare", *extra,
                              "--compare-divider-top-ohm", "120000", "--compare-divider-bottom-ohm", "100000")
            self.assertEqual(nominal.stdout, base.stdout)
        plain = run_cli("--usage-patterns")
        with_opt = run_cli("--usage-patterns", "--compare-divider-top-ohm", "90000",
                           "--compare-divider-bottom-ohm", "50000")
        self.assertEqual(with_opt.stdout, plain.stdout)

    def test_cli_profile_compare_divider_resistors_rows_match_simulation(self):
        result = run_cli(
            "--profile-compare", "--divider-drain",
            "--compare-usage-pattern", "moderate", "--compare-temperature", "nominal",
            "--compare-divider-top-ohm", "110000", "--compare-divider-bottom-ohm", "90000",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Divider resistor pairs compared (top/bottom): report (default), 110000/90000.",
                      result.stdout)
        self.assertIn("Divider resistors top/bottom (ohm) | Temperature", result.stdout)
        name = "Moderate use (4 presses/day, notify off)"
        row = next(line for line in result.stdout.splitlines()
                   if line.strip().startswith(name) and " | 110000/90000 | Nominal" in line)
        top, bottom = Decimal(110000), Decimal(90000)
        _, error = bl._divider_ratio_and_error(top, bottom)
        scenario = bl.Scenario(name, Decimal(4), self.constants.default_timer_wakes_per_day, Decimal(0),
                               divider_drain_ma=bl.divider_standing_drain_ma(top, bottom))
        expected = [
            bl._format_transition_days(bl.simulate_lifecycle(
                profile, scenario, self.constants, divider_ratio_error_pct=error))
            for profile in (self.constants.alkaline, self.constants.nimh)
        ]
        self.assertEqual(row.strip().split(" | ")[-2:], expected)

    def test_cli_profile_compare_divider_resistors_combine_and_validate(self):
        combined = run_cli(
            "--profile-compare", "--compare-usage-pattern", "moderate",
            "--compare-load-collapse-threshold-v", "3.2",
            "--compare-divider-top-ohm", "110000", "--compare-divider-bottom-ohm", "90000",
        )
        self.assertEqual(combined.returncode, 0, combined.stderr)
        self.assertIn("divider resistor pairs", combined.stdout)
        for args in (("--compare-divider-top-ohm", "110000"),
                     ("--compare-divider-top-ohm", "0", "--compare-divider-bottom-ohm", "1"),
                     ("--compare-divider-top-ohm", "x", "--compare-divider-bottom-ohm", "1")):
            self.assertNotEqual(run_cli("--profile-compare", *args).returncode, 0)
        derating = {"alkaline": (Decimal(20), Decimal(5)), "nimh": (Decimal(10), Decimal(3))}
        args = (bl.default_scenarios(self.constants), self.constants,
                (self.constants.alkaline, self.constants.nimh), derating)
        with self.assertRaises(ValueError):
            bl._format_profile_comparison(*args, compare_divider_resistors=[("0", "1")])
        self.assertEqual(bl._format_profile_comparison(*args, compare_divider_resistors=()),
                         bl._format_profile_comparison(*args))

    def test_cli_profile_compare_divider_resistors_show_drain_used(self):
        result = run_cli(
            "--divider-drain", "--profile-compare", "--compare-usage-pattern", "moderate",
            "--compare-temperature", "winter", "--compare-divider-drain-ma", "0.5",
            "--compare-divider-top-ohm", "110000", "--compare-divider-bottom-ohm", "90000",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = [line for line in result.stdout.splitlines() if line.lstrip().startswith("Moderate use") and " | 110000/90000 | Winter" in line]
        self.assertTrue(rows)
        for row in rows:
            self.assertIn(" | 0.03 | 0.72 | ", row)
            self.assertNotIn(" | 0.5 | ", row)


if __name__ == "__main__":
    unittest.main()
