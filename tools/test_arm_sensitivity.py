import importlib.util
from math import cos, radians, sqrt
from pathlib import Path
from statistics import correlation, mean, stdev
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("arm_sensitivity.py")


def load_module():
    spec = importlib.util.spec_from_file_location("arm_sensitivity_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(*args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True)


def parse_sweep_table(text):
    rows = []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if cells[0] in ("shaft_off (mm)", "error (deg)", "tilt (deg)", "Case", "felt (mm)",
                        "plate offset (mm)", "R (mm)", "stiffness scale (x)",
                        "travel scale (x)", "torque scale (x)", "arm flex (deg)",
                        "horn twist (deg)", "lag (%)", "cancellation (%)",
                        "pivot offset (mm)", "vertical offset (mm)", "dome height (mm)",
                        "elapsed (months)", "radius diff (mm)", "horn tol (mm)",
                        "tape (mm)", "trim (deg)", "teeth") or set(cells[0]) == {"-"}:
            continue
        rows.append(cells)
    return rows


class ArmSensitivityTest(unittest.TestCase):
    def test_bracket_creep_sweep_reverses_plate_protrusion(self):
        out = run("--bracket-creep-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("analysis inputs", out.stdout)
        self.assertIn("away from the wall", out.stdout)
        plate = run("--plate-protrusion-sweep", "--plate-offsets=0,-0.5,-1")
        self.assertEqual(plate.returncode, 0, plate.stderr)
        plate_rows = parse_sweep_table(plate.stdout)
        expected = [
            ["0", *plate_rows[0][-2:], "0.00", "6.40", "0.00", "0.00"],
            ["0.5", *plate_rows[1][-2:], "2.02", "4.67", "-1.73", "-2.02"],
            ["1", *plate_rows[2][-2:], "4.17", "2.87", "-3.53", "-4.17"],
        ]
        self.assertEqual(parse_sweep_table(out.stdout),
                         [[month, *row] for month in ("6", "12") for row in expected])

    def test_bracket_creep_sweep_custom_inputs_and_unreachable_target(self):
        out = run("--bracket-creep-sweep", "--creep-months", "3.5",
                  "--creep-drifts", "0,5,100", "--swing", "12")
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual(rows[0], ["3.5", "0", "4.60", "12.00", "0.00", "7.40", "0.00", "0.00"])
        self.assertLess(float(rows[1][5]), 0)
        self.assertEqual(rows[1][3:5], ["n/a", "n/a"])
        self.assertEqual(rows[1][-1], "n/a")
        self.assertEqual(rows[2], ["3.5", "100", *(["n/a"] * 6)])

    def test_bracket_creep_sweep_rejects_invalid_inputs(self):
        mode = "--bracket-creep-sweep"
        cases = [("--creep-drifts", "0"), ("--creep-months", "6"),
                 (mode, "--plate-protrusion-sweep"), (mode, "--foam-tapes", "1"),
                 (mode, "--delta", "1"), (mode, "--swing", "46"), (mode, "--swing", "1")]
        cases.extend((mode, flag, value) for flag in ("--creep-drifts", "--creep-months")
                     for value in ("", "0,", "-1,0", "nan", "inf", "1e999"))
        for args in cases:
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_plate_dome_sweep_at_nominal_geometry(self):
        out = run("--plate-dome-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("analysis inputs", out.stdout)
        self.assertIn("zero dome", out.stdout)
        for pad in ("upper", "lower"):
            for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)"):
                self.assertIn(f"{pad} {metric}", out.stdout)
        expected = [
            ("0", ["2.62 (+0.00)", "1.42 (+0.00)", "4.60 (+0.00)"]),
            ("0.5", ["2.12 (-0.50)", "0.92 (-0.50)", "2.93 (-1.67)"]),
            ("1", ["1.62 (-1.00)", "0.42 (-1.00)", "1.31 (-3.29)"]),
            ("1.5", ["1.12 (-1.50)", "-0.08 (-1.50)", "-0.26 (-4.86)"]),
        ]
        self.assertEqual(parse_sweep_table(out.stdout),
                         [[height, *pad, *pad] for height, pad in expected])

    def test_plate_dome_sweep_custom_heights(self):
        out = run("--plate-dome-sweep", "--dome-heights", "100,0.25")
        self.assertEqual(out.returncode, 0, out.stderr)
        high = ["-97.38 (-100.00)", "-98.58 (-100.00)", "n/a"]
        low = ["2.37 (-0.25)", "1.17 (-0.25)", "3.76 (-0.84)"]
        self.assertEqual(parse_sweep_table(out.stdout), [["100", *high, *high], ["0.25", *low, *low]])

    def test_plate_dome_sweep_rejects_invalid_inputs(self):
        mode = "--plate-dome-sweep"
        cases = [
            ("--dome-heights", "0"),
            (mode, "--sweep"),
            (mode, "--plate-protrusion-sweep"),
            (mode, "--rocker-pivot-offset-sweep"),
            (mode, "--plate-offsets", "0"),
            (mode, "--swing", "12"),
        ]
        cases.extend((mode, "--dome-heights", value)
                     for value in ("", "0,", "-0.5,0", "nan", "inf", "1e999"))
        for args in cases:
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_rocker_pivot_offset_sweep_at_nominal_geometry(self):
        out = run("--rocker-pivot-offset-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("analysis inputs", out.stdout)
        self.assertIn("toward the upper pad", out.stdout)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["-4", "2.62", "1.15", "3.72", "9.98", "2.62", "1.68", "5.50", "12.04"],
            ["-2", "2.62", "1.28", "4.16", "10.49", "2.62", "1.55", "5.05", "11.52"],
            ["0", "2.62", "1.42", "4.60", "11.00", "2.62", "1.42", "4.60", "11.00"],
            ["+2", "2.62", "1.55", "5.05", "11.52", "2.62", "1.28", "4.16", "10.49"],
            ["+4", "2.62", "1.68", "5.50", "12.04", "2.62", "1.15", "3.72", "9.98"],
        ])

    def test_rocker_pivot_offset_sweep_custom_inputs(self):
        out = run("--rocker-pivot-offset-sweep", "--pivot-offsets", "-1.5,0,+0.5", "--swing", "12")
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual([row[0] for row in rows], ["-1.5", "0", "+0.5"])
        self.assertEqual(rows[1], ["0", "2.62", "1.42", "4.60", "12.00", "2.62", "1.42", "4.60", "12.00"])

    def test_rocker_pivot_offset_sweep_rejects_invalid_inputs(self):
        mode = "--rocker-pivot-offset-sweep"
        cases = [
            ("--pivot-offsets", "0"),
            (mode, "--sweep"),
            (mode, "--command-lag-sweep"),
            (mode, "--shaft-offsets", "0"),
            (mode, "--delta", "1"),
            (mode, "--swing", "46"),
        ]
        cases.extend((mode, "--pivot-offsets", value) for value in ("", "0,", "nan", "inf", "1e999"))
        for args in cases:
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_vertical_offset_sweep_at_nominal_geometry(self):
        out = run("--vertical-offset-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("analysis inputs, not measurements", out.stdout)
        self.assertIn("above rocker-centre height", out.stdout)
        self.assertIn("1.75 mm", out.stdout)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, out.stdout)
        for pad in ("upper", "lower"):
            for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)", "required swing (deg)"):
                self.assertIn(f"{pad} {metric}", out.stdout)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual(rows, [
            ["-3", "2.62", "1.61", "5.27", "11.78", "2.62", "1.22", "3.94", "10.24"],
            ["-1.5", "2.62", "1.51", "4.93", "11.39", "2.62", "1.32", "4.27", "10.62"],
            ["0", "2.62", "1.42", "4.60", "11.00", "2.62", "1.42", "4.60", "11.00"],
            ["+1.5", "2.62", "1.32", "4.27", "10.62", "2.62", "1.51", "4.93", "11.39"],
            ["+3", "2.62", "1.22", "3.94", "10.24", "2.62", "1.61", "5.27", "11.78"],
        ])
        # Opposite vertical offsets swap upper and lower pad results.
        for neg_row, pos_row in zip(rows, reversed(rows)):
            self.assertEqual(neg_row[1:5], pos_row[5:9])
        # Positive servo vertical offset matches an equal and opposite rocker pivot offset.
        pivot = run("--rocker-pivot-offset-sweep", "--pivot-offsets", "3,1.5,0,-1.5,-3")
        self.assertEqual(pivot.returncode, 0, pivot.stderr)
        self.assertEqual([row[1:] for row in rows], [row[1:] for row in parse_sweep_table(pivot.stdout)])

    def test_vertical_offset_sweep_custom_inputs_and_unreachable_target(self):
        out = run("--vertical-offset-sweep", "--vertical-offsets", "-2,0,+2,100", "--swing", "12")
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual([row[0] for row in rows], ["-2", "0", "+2", "+100"])
        self.assertEqual(rows[1], ["0", "2.62", "1.42", "4.60", "12.00", "2.62", "1.42", "4.60", "12.00"])
        self.assertEqual(rows[0][1:5], rows[2][5:9])
        self.assertEqual(rows[0][5:9], rows[2][1:5])
        # Large positive offset shifts the lower out-tilted face beyond reach while
        # pushing the upper out-tilted face past the rest pad position.
        self.assertLess(float(rows[3][2]), 0)
        self.assertEqual(rows[3][7:9], ["n/a", "n/a"])

    def test_vertical_offset_sweep_rejects_invalid_inputs(self):
        mode = "--vertical-offset-sweep"
        cases = [
            ("--vertical-offsets", "0"),
            (mode, "--sweep"),
            (mode, "--rocker-pivot-offset-sweep"),
            (mode, "--asymmetric-pad-radius-sweep"),
            (mode, "--worst-corner"),
            (mode, "--monte-carlo"),
            (mode, "--pivot-offsets", "0"),
            (mode, "--plate-offsets", "0"),
            (mode, "--delta", "1"),
            (mode, "--delta-deg", "1"),
            (mode, "--swing", "0"),
            (mode, "--swing", "46"),
        ]
        cases.extend((mode, "--vertical-offsets", value)
                     for value in ("", "0,", "nan", "inf", "1e999", "abc"))
        for args in cases:
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_vertical_offset_sweep_rejects_reference_swing_before_first_touch(self):
        out = run("--vertical-offset-sweep", "--swing", "1")
        self.assertEqual(out.returncode, 2)
        self.assertIn("--swing must give positive nominal press depth", out.stderr)
        self.assertEqual(out.stdout, "")

    def test_dome_vertical_sweep_at_nominal_geometry_and_single_axis_edges(self):
        out = run("--dome-vertical-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("stated analysis inputs, not measurements", out.stdout)
        self.assertIn("#338", out.stdout)
        self.assertIn("#378", out.stdout)
        self.assertIn("1.75 mm", out.stdout)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, out.stdout)
        for pad in ("upper", "lower"):
            for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)", "required swing (deg)"):
                self.assertIn(f"{pad} {metric}", out.stdout)
        rows = parse_sweep_table(out.stdout)
        expected = [
            ["0", "-3", "2.62", "1.61", "5.27", "11.78", "2.62", "1.22", "3.94", "10.24"],
            ["0", "-1.5", "2.62", "1.51", "4.93", "11.39", "2.62", "1.32", "4.27", "10.62"],
            ["0", "0", "2.62", "1.42", "4.60", "11.00", "2.62", "1.42", "4.60", "11.00"],
            ["0", "+1.5", "2.62", "1.32", "4.27", "10.62", "2.62", "1.51", "4.93", "11.39"],
            ["0", "+3", "2.62", "1.22", "3.94", "10.24", "2.62", "1.61", "5.27", "11.78"],
            ["0.5", "-3", "2.12", "1.11", "3.58", "9.82", "2.12", "0.72", "2.29", "8.35"],
            ["0.5", "-1.5", "2.12", "1.01", "3.25", "9.45", "2.12", "0.82", "2.61", "8.71"],
            ["0.5", "0", "2.12", "0.92", "2.93", "9.08", "2.12", "0.92", "2.93", "9.08"],
            ["0.5", "+1.5", "2.12", "0.82", "2.61", "8.71", "2.12", "1.01", "3.25", "9.45"],
            ["0.5", "+3", "2.12", "0.72", "2.29", "8.35", "2.12", "1.11", "3.58", "9.82"],
            ["1", "-3", "1.62", "0.61", "1.94", "7.95", "1.62", "0.22", "0.69", "6.54"],
            ["1", "-1.5", "1.62", "0.51", "1.62", "7.59", "1.62", "0.32", "1.00", "6.89"],
            ["1", "0", "1.62", "0.42", "1.31", "7.24", "1.62", "0.42", "1.31", "7.24"],
            ["1", "+1.5", "1.62", "0.32", "1.00", "6.89", "1.62", "0.51", "1.62", "7.59"],
            ["1", "+3", "1.62", "0.22", "0.69", "6.54", "1.62", "0.61", "1.94", "7.95"],
            ["1.5", "-3", "1.12", "0.11", "0.35", "6.16", "1.12", "-0.28", "-0.87", "4.80"],
            ["1.5", "-1.5", "1.12", "0.01", "0.04", "5.82", "1.12", "-0.18", "-0.57", "5.14"],
            ["1.5", "0", "1.12", "-0.08", "-0.26", "5.47", "1.12", "-0.08", "-0.26", "5.47"],
            ["1.5", "+1.5", "1.12", "-0.18", "-0.57", "5.14", "1.12", "0.01", "0.04", "5.82"],
            ["1.5", "+3", "1.12", "-0.28", "-0.87", "4.80", "1.12", "0.11", "0.35", "6.16"],
        ]
        self.assertEqual(rows, expected)
        # Opposite vertical offsets at the same dome height swap upper and lower pad results.
        for start in range(0, len(rows), 5):
            block = rows[start:start + 5]
            for neg_row, pos_row in zip(block, reversed(block)):
                self.assertEqual(neg_row[2:6], pos_row[6:10])
        # Zero-dome edge matches #378 (--vertical-offset-sweep) cell-for-cell.
        vertical = run("--vertical-offset-sweep")
        self.assertEqual(vertical.returncode, 0, vertical.stderr)
        zero_dome_rows = [row[1:] for row in rows if row[0] == "0"]
        self.assertEqual(zero_dome_rows, parse_sweep_table(vertical.stdout))
        # Zero-vertical-offset edge matches #338 (--plate-dome-sweep) clearances and first touch.
        dome = run("--plate-dome-sweep")
        self.assertEqual(dome.returncode, 0, dome.stderr)
        dome_rows = parse_sweep_table(dome.stdout)
        zero_vert_rows = [row for row in rows if row[1] == "0"]
        self.assertEqual(len(zero_vert_rows), len(dome_rows))
        for combined_row, dome_row in zip(zero_vert_rows, dome_rows):
            self.assertEqual(combined_row[0], dome_row[0])
            dome_primary = [cell.split(" ")[0] for cell in dome_row[1:]]
            self.assertEqual(combined_row[2:5] + combined_row[6:9], dome_primary)
        # Zero-vertical-offset required swing also matches equivalent positive plate protrusion.
        protrusion = run("--plate-protrusion-sweep", "--plate-offsets", "0,0.5,1,1.5")
        self.assertEqual(protrusion.returncode, 0, protrusion.stderr)
        self.assertEqual(
            [row[5] for row in zero_vert_rows],
            [row[4] for row in parse_sweep_table(protrusion.stdout)],
        )

    def test_dome_vertical_sweep_custom_inputs_and_unreachable_target(self):
        out = run("--dome-vertical-sweep", "--dome-heights", "-0,0.75,100",
                  "--vertical-offsets", "-2,0,+2,100", "--swing", "12")
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual(len(rows), 12)
        self.assertEqual([row[:2] for row in rows[:4]],
                         [["0", "-2"], ["0", "0"], ["0", "+2"], ["0", "+100"]])
        # Zero-dome edge matches custom #378 output at --swing 12.
        vertical = run("--vertical-offset-sweep", "--vertical-offsets", "-2,0,+2,100", "--swing", "12")
        self.assertEqual(vertical.returncode, 0, vertical.stderr)
        self.assertEqual([row[1:] for row in rows[:4]], parse_sweep_table(vertical.stdout))
        # Zero-vertical-offset edge matches custom #338 output.
        dome = run("--plate-dome-sweep", "--dome-heights", "0,0.75,100")
        self.assertEqual(dome.returncode, 0, dome.stderr)
        zero_vert_rows = [row for row in rows if row[1] == "0"]
        for combined_row, dome_row in zip(zero_vert_rows, parse_sweep_table(dome.stdout)):
            self.assertEqual(combined_row[0], dome_row[0])
            self.assertEqual(combined_row[2:5] + combined_row[6:9],
                             [cell.split(" ")[0] for cell in dome_row[1:]])
        # Large dome pushes both pads past reach (n/a swings, negative rest clearances).
        high_zero = rows[9]
        self.assertEqual(high_zero[:2], ["100", "0"])
        self.assertLess(float(high_zero[2]), 0)
        self.assertEqual(high_zero[4:6], ["n/a", "n/a"])
        self.assertEqual(high_zero[8:10], ["n/a", "n/a"])

    def test_dome_vertical_sweep_rejects_invalid_inputs(self):
        mode = "--dome-vertical-sweep"
        cases = [
            ("--dome-heights", "0", "--sweep"),
            ("--vertical-offsets", "0", "--sweep"),
            ("--plate-dome-sweep", "--vertical-offsets", "0"),
            ("--vertical-offset-sweep", "--dome-heights", "0"),
            (mode, "--sweep"),
            (mode, "--plate-dome-sweep"),
            (mode, "--vertical-offset-sweep"),
            (mode, "--rocker-pivot-offset-sweep"),
            (mode, "--asymmetric-pad-radius-sweep"),
            (mode, "--worst-corner"),
            (mode, "--monte-carlo"),
            (mode, "--pivot-offsets", "0"),
            (mode, "--plate-offsets", "0"),
            (mode, "--delta", "1"),
            (mode, "--delta-deg", "1"),
            (mode, "--swing", "0"),
            (mode, "--swing", "1"),
            (mode, "--swing", "46"),
            (mode, "--dome-heights", "1.75e308", "--vertical-offsets", "1e308"),
        ]
        cases.extend((mode, "--dome-heights", value)
                     for value in ("", "0,", "-0.5,0", "nan", "inf", "1e999", "abc"))
        cases.extend((mode, "--vertical-offsets", value)
                     for value in ("", "0,", "nan", "inf", "1e999", "abc"))
        for args in cases:
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_dome_vertical_sweep_preserves_dome_clearance_sign_near_contact(self):
        # Each height puts one of the faces just past the pad's rest position.
        heights = ("--dome-heights", "1.4152236892,2.6152236892")
        dome = run("--plate-dome-sweep", *heights)
        combined = run("--dome-vertical-sweep", *heights, "--vertical-offsets", "0")
        self.assertEqual(dome.returncode, 0, dome.stderr)
        self.assertEqual(combined.returncode, 0, combined.stderr)
        self.assertEqual(
            [row[2:5] + row[6:9] for row in parse_sweep_table(combined.stdout)],
            [[cell.split()[0] for cell in row[1:]] for row in parse_sweep_table(dome.stdout)],
        )

    def test_dome_vertical_options_preserve_dome_heights_abbreviations(self):
        expected = run("--plate-dome-sweep", "--dome-heights", "0,0.5")
        self.assertEqual(expected.returncode, 0, expected.stderr)
        for option in ("--do", "--dom", "--dome", "--dome-"):
            with self.subTest(option=option):
                out = run("--plate-dome-sweep", option, "0,0.5")
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(out.stdout, expected.stdout)
                self.assertEqual(out.stderr, expected.stderr)

    def test_command_lag_sweep_at_nominal_geometry(self):
        out = run("--command-lag-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("analysis inputs", out.stdout)
        self.assertIn("hold begins", out.stdout)
        self.assertIn("1.75 mm", out.stdout)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["0", "11.00", "1.75", "4.60", "6.40", "0.00"],
            ["10", "9.90", "1.47", "4.60", "5.30", "-1.10"],
            ["25", "8.25", "1.03", "4.60", "3.65", "-2.75"],
            ["50", "5.50", "0.26", "4.60", "0.90", "-5.50"],
        ])

    def test_command_lag_sweep_custom_swing_and_missed_touch(self):
        out = run("--command-lag-sweep", "--swing", "12", "--lag-fractions", "0.125,0.75,1")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["12.5", "10.50", "1.63", "4.60", "5.90", "-1.50"],
            ["75", "3.00", "-0.48", "4.60", "-1.60", "-9.00"],
            ["100", "0.00", "-1.42", "4.60", "-4.60", "-12.00"],
        ])

    def test_command_lag_sweep_rejects_invalid_inputs(self):
        mode = "--command-lag-sweep"
        cases = [
            ("--lag-fractions", "0.25"),
            (mode, "--sweep"),
            (mode, "--arm-flex-sweep"),
            (mode, "--plate-offsets", "0"),
            (mode, "--delta", "1"),
            (mode, "--swing", "4"),
            (mode, "--swing", "46"),
        ]
        cases.extend((mode, "--lag-fractions", value)
                     for value in ("", "0,", "-0.1,0", "nan", "inf", "1.00000000000000001"))
        for args in cases:
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_arm_flex_reduces_loaded_swing_at_nominal_geometry(self):
        out = run("--arm-flex-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("analysis inputs", out.stdout)
        self.assertIn("reference press load", out.stdout)
        self.assertIn("1.75 mm", out.stdout)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["0", "11.00", "4.60", "11.00", "6.40", "0.00"],
            ["1", "10.00", "4.60", "12.00", "6.40", "-1.00"],
            ["2", "9.00", "4.60", "13.00", "6.40", "-2.00"],
            ["3", "8.00", "4.60", "14.00", "6.40", "-3.00"],
        ])

    def test_arm_flex_custom_inputs(self):
        out = run("--arm-flex-sweep", "--swing", "12", "--flex-deflections", "0.5,1.25")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["0.5", "11.50", "4.60", "12.50", "7.40", "-0.50"],
            ["1.25", "10.75", "4.60", "13.25", "7.40", "-1.25"],
        ])

    def test_horn_flex_reduces_loaded_swing_at_nominal_geometry(self):
        out = run("--horn-flex-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("analysis inputs, not measurements", out.stdout)
        self.assertIn("reference press load", out.stdout)
        self.assertIn("1.75 mm", out.stdout)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, out.stdout)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["0", "11.00", "0.00", "4.60", "11.00", "6.40", "0.00", "0.00"],
            ["1", "10.00", "1.00", "4.60", "12.00", "6.40", "0.00", "-1.00"],
            ["2", "9.00", "2.00", "4.60", "13.00", "6.40", "0.00", "-2.00"],
            ["3", "8.00", "3.00", "4.60", "14.00", "6.40", "0.00", "-3.00"],
        ])

    def test_horn_flex_custom_inputs(self):
        out = run("--horn-flex-sweep", "--swing", "12", "--horn-twists", "0.5,1.25,0.015")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["0.5", "11.50", "0.50", "4.60", "12.50", "7.40", "0.00", "-0.50"],
            ["1.25", "10.75", "1.25", "4.60", "13.25", "7.40", "0.00", "-1.25"],
            ["0.015", "11.98", "0.01", "4.60", "12.02", "7.40", "0.00", "-0.01"],
        ])

    def test_horn_flex_rejects_invalid_inputs(self):
        mode = "--horn-flex-sweep"
        cases = [
            ("--horn-twists", "0"),
            (mode, "--sweep"),
            (mode, "--arm-flex-sweep"),
            (mode, "--worst-corner"),
            (mode, "--flex-deflections", "1"),
            (mode, "--delta", "1"),
            (mode, "--swing", "4"),
            (mode, "--swing", "46"),
        ]
        cases.extend((mode, "--horn-twists", value)
                     for value in ("", "0,", "-1,0", "nan", "inf", "1e999"))
        for args in cases:
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_worst_corner_combines_studied_endpoints(self):
        out = run("--worst-corner")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("n/a means the threshold is unreachable", out.stdout)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["Shaft offset (mm)", "0", "-1", "+1"],
            ["Foam thickness (mm)", "0", "1", "0"],
            ["Remaining felt (mm)", "2", "1", "2"],
            ["Pad tilt edge (deg)", "0", "+1", "-1"],
            ["Plate protrusion offset (mm)", "0", "-1", "+1"],
            ["Upper rest-angle error (deg)", "0", "+3", "-3"],
            ["First-touch swing (deg)", "4.60", "28.43", "-6.87"],
            ["Required swing (deg)", "11.00", "n/a", "-1.51"],
            ["First-touch margin (deg)", "6.40", "-17.43", "17.87"],
            ["Full-press margin (deg)", "0.00", "n/a", "12.51"],
        ])

    def test_worst_corner_ranks_each_axis_from_nominal(self):
        corner = run("--worst-corner")
        ranked = run("--worst-corner", "--axis-ranking")
        self.assertEqual(ranked.returncode, 0, ranked.stderr)
        self.assertTrue(ranked.stdout.startswith(corner.stdout))
        header, *rows = parse_sweep_table(ranked.stdout[len(corner.stdout):])
        self.assertEqual(header, ["Axis", "Nominal", "Adverse", "Required swing (deg)",
                                  "Full-press margin loss (deg)"])
        self.assertEqual(rows, [
            ["Shaft offset (mm)", "0", "-1", "15.17", "4.17"],
            ["Foam thickness (mm)", "0", "1", "15.17", "4.17"],
            ["Remaining felt (mm)", "2", "1", "15.17", "4.17"],
            ["Plate protrusion offset (mm)", "0", "-1", "15.17", "4.17"],
            ["Upper rest-angle error (deg)", "0", "+3", "14.00", "3.00"],
            ["Pad tilt edge (deg)", "0", "+1", "13.86", "2.86"],
        ])

    def test_monte_carlo_reports_reproducible_combined_reach(self):
        out = run("--monte-carlo")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(run("--monte-carlo").stdout, out.stdout)
        baseline = out.stdout.split("\nMitigated Monte Carlo reach", 1)[0]
        self.assertIn("Seed 351, 10000 draws", baseline)
        self.assertIn("Analysis inputs", baseline)
        self.assertIn("Inside the 11-15 deg tuning window: 3035/10000 draws (30.35%)", baseline)
        self.assertIn("Unreachable target: 0/10000 draws", baseline)
        self.assertEqual(parse_sweep_table(baseline), [
            ["Axis", "Minimum", "Maximum"],
            ["Shaft offset (mm)", "-1", "1"],
            ["Foam thickness (mm)", "0", "1"],
            ["Remaining felt after compression (mm)", "1", "2"],
            ["Pad tilt edge (deg)", "-1", "1"],
            ["Plate protrusion offset (mm)", "-1", "1"],
            ["Upper rest-angle error (deg)", "-3", "3"],
            ["Min", "Q1", "Median", "Q3", "Max"],
            ["0.17", "11.98", "15.10", "18.59", "36.76"],
        ])

    def test_monte_carlo_reports_full_seating_cancellation_on_the_same_draws(self):
        out = run("--monte-carlo")
        self.assertEqual(out.returncode, 0, out.stderr)
        _, heading, mitigated = out.stdout.partition("\nMitigated Monte Carlo reach")
        self.assertTrue(heading)
        self.assertIn("#216", mitigated)
        self.assertIn("Inside the 11-15 deg tuning window: 3973/10000 draws (39.73%)", mitigated)
        self.assertIn("Unreachable target: 0/10000 draws", mitigated)
        self.assertEqual(parse_sweep_table(mitigated), [
            ["Min", "Q1", "Median", "Q3", "Max"],
            ["2.76", "10.45", "12.97", "15.58", "25.87"],
        ])

    def test_monte_carlo_rest_trim_mitigation_preserves_existing_and_is_reproducible(self):
        plain = run("--monte-carlo")
        out = run("--monte-carlo", "--rest-trim-mitigation")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.startswith(plain.stdout))
        self.assertEqual(run("--monte-carlo", "--rest-trim-mitigation").stdout, out.stdout)
        view = out.stdout[len(plain.stdout):]
        self.assertIn("Rest-angle trim mitigation Monte Carlo reach", view)
        self.assertIn("range -3 to 3 deg", view)
        self.assertIn("Inside the 11-15 deg tuning window: 2856/10000 draws (28.56%)", view)
        self.assertIn("Inside the 11-15 deg tuning window: 3655/10000 draws (36.55%)", view)
        self.assertEqual(parse_sweep_table(view), [
            ["Min", "Q1", "Median", "Q3", "Max"],
            ["-0.10", "11.75", "15.15", "18.76", "38.12"],
            ["Min", "Q1", "Median", "Q3", "Max"],
            ["0.70", "10.14", "12.96", "15.84", "26.13"],
        ])

    def test_monte_carlo_rest_trim_mitigation_zero_range_reproduces_existing(self):
        out = run("--monte-carlo", "--rest-trim-mitigation", "--rest-trims", "0,-0")
        self.assertEqual(out.returncode, 0, out.stderr)
        view = out.stdout.split("Rest-angle trim mitigation", 1)[1]
        self.assertIn("Inside the 11-15 deg tuning window: 3035/10000 draws (30.35%)", view)
        self.assertIn("3973/10000 draws (39.73%)", view)

    def test_monte_carlo_rest_trim_mitigation_rejects_invalid_inputs(self):
        for args in (
            ("--rest-trim-mitigation",),
            ("--monte-carlo", "--rest-trims", "1"),
            ("--monte-carlo", "--rest-trim-mitigation", "--rest-trims", "95,0"),
            ("--monte-carlo", "--rest-trim-mitigation", "--rest-trims", "nan"),
            ("--monte-carlo", "--rest-trim-mitigation", "--swing", "12"),
        ):
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)

    def test_monte_carlo_axis_ranking_preserves_existing_and_is_reproducible(self):
        plain = run("--monte-carlo")
        out = run("--monte-carlo", "--mc-axis-ranking")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.startswith(plain.stdout))
        self.assertEqual(run("--monte-carlo", "--mc-axis-ranking").stdout, out.stdout)
        view = out.stdout[len(plain.stdout):]
        self.assertIn("Monte Carlo per-axis contribution ranking", view)
        rows = [row for row in parse_sweep_table(view) if row[0].isdigit()]
        self.assertEqual(len(rows), 12)
        for block in (rows[:6], rows[6:]):
            self.assertEqual(sorted(r[0] for r in block), ["1", "2", "3", "4", "5", "6"])
            reductions = [float(r[5]) for r in block]
            self.assertEqual(reductions, sorted(reductions, reverse=True))
        # Seating cancellation removes shaft offset and foam displacement, so they contribute nothing.
        self.assertEqual({r[1] for r in rows[6:] if r[5] == "0.00"},
                         {"Shaft offset (mm)", "Foam thickness (mm)"})
        self.assertEqual(rows[0][1], "Shaft offset (mm)")
        self.assertEqual(rows[6][1], "Plate protrusion offset (mm)")

    def test_monte_carlo_axis_ranking_rejects_invalid_inputs(self):
        for args in (("--mc-axis-ranking",), ("--monte-carlo", "--mc-axis-ranking", "--swing", "12")):
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)

    def test_monte_carlo_cancel_fraction_preserves_existing_and_is_reproducible(self):
        plain = run("--monte-carlo")
        out = run("--monte-carlo", "--mc-cancel-fraction")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.startswith(plain.stdout))
        self.assertEqual(run("--monte-carlo", "--mc-cancel-fraction").stdout, out.stdout)
        view = out.stdout[len(plain.stdout):]
        self.assertIn("Per-unit seating-cancellation fraction Monte Carlo reach", view)
        rows = [r for r in parse_sweep_table(view) if r[0].startswith(("fixed", "per unit"))]
        self.assertEqual([r[0] for r in rows], [
            "fixed 0%", "fixed 25%", "fixed 50%", "fixed 75%", "fixed 100%",
            "per unit, uniform 0-100%"])
        self.assertEqual(rows[0][1], "3035/10000 (30.35%)")
        self.assertEqual(rows[4][1], "3973/10000 (39.73%)")

    def test_monte_carlo_cancel_fraction_zero_width_reproduces_fixed_tables(self):
        for text, label in (("0,0", "fixed 0%"), ("100,100", "fixed 100%")):
            with self.subTest(range=text):
                out = run("--monte-carlo", "--mc-cancel-fraction", "--cancel-fraction-range", text)
                self.assertEqual(out.returncode, 0, out.stderr)
                rows = {r[0]: r[1:] for r in parse_sweep_table(out.stdout)
                        if r[0].startswith(("fixed", "per unit"))}
                self.assertEqual(rows[f"per unit, uniform {text.split(',')[0]}-{text.split(',')[1]}%"],
                                 rows[label])

    def test_monte_carlo_cancel_fraction_rejects_invalid_inputs(self):
        for args in (
            ("--mc-cancel-fraction",),
            ("--cancel-fraction-range", "0,100"),
            ("--monte-carlo", "--cancel-fraction-range", "0,100"),
            ("--monte-carlo", "--mc-cancel-fraction", "--cancel-fraction-range", "0,101"),
            ("--monte-carlo", "--mc-cancel-fraction", "--cancel-fraction-range=-1,50"),
            ("--monte-carlo", "--mc-cancel-fraction", "--cancel-fraction-range", "50"),
            ("--monte-carlo", "--mc-cancel-fraction", "--cancel-fraction-range", "nan,50"),
            ("--monte-carlo", "--mc-cancel-fraction", "--swing", "12"),
        ):
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)

    def test_monte_carlo_delta_fractions_preserve_existing_and_match_summary(self):
        plain = run("--monte-carlo")
        out = run("--monte-carlo", "--mc-delta-fractions")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.startswith(plain.stdout))
        self.assertEqual(run("--monte-carlo", "--mc-delta-fractions").stdout, out.stdout)
        view = out.stdout[len(plain.stdout):]
        self.assertIn("Tuning delta coverage Monte Carlo", view)
        rows = [r for r in parse_sweep_table(view) if r[0] in ("11", "12", "13", "14", "15")]
        self.assertEqual([r[0] for r in rows], ["11", "12", "13", "14", "15"])
        self.assertEqual(rows[0][1:], ["1887/10000 (18.87%)", "3006/10000 (30.06%)"])
        self.assertEqual(rows[4][1:], ["4922/10000 (49.22%)", "6979/10000 (69.79%)"])
        for col in (1, 2):
            counts = [int(r[col].split("/")[0]) for r in rows]
            self.assertEqual(counts, sorted(counts))

    def test_monte_carlo_delta_fractions_consistent_with_quartiles(self):
        module = load_module()
        swings = [None, 1.0, 5.0, 11.0, 12.5, 14.0, 15.0, 15.5, 20.0, 30.0]
        self.assertEqual(module.delta_coverage(swings), [3, 3, 4, 5, 6])
        self.assertEqual(module.delta_coverage([11.0 + 1e-12, None]), [1, 1, 1, 1, 1])
        out = run("--monte-carlo", "--mc-delta-fractions").stdout
        stat_rows = [r for r in parse_sweep_table(out) if len(r) == 5 and r[0].replace(".", "").isdigit()]
        cover = {r[0]: r[1:] for r in parse_sweep_table(out) if len(r) == 3 and r[0] in ("11", "12", "13", "14", "15")}
        for (min_, q1, median, q3, max_), col in zip(stat_rows[:2], (0, 1)):
            for delta, cells in cover.items():
                frac = int(cells[col].split("/")[0]) / 10000
                if float(delta) < float(q1):
                    self.assertLess(frac, 0.25 + 1e-9)
                if float(delta) < float(median):
                    self.assertLess(frac, 0.5)
                if float(delta) > float(median):
                    self.assertGreater(frac, 0.5 - 0.02)
                if float(delta) < float(q3):
                    self.assertLess(frac, 0.75)

    def test_monte_carlo_delta_fractions_requires_monte_carlo(self):
        out = run("--mc-delta-fractions")
        self.assertEqual(out.returncode, 2)
        self.assertIn("INVALID", out.stderr)

    def test_monte_carlo_correlated_draws_reproduces_zero_and_preserves_baseline(self):
        independent = run("--monte-carlo")
        correlated = run("--monte-carlo", "--correlated-draws")
        self.assertEqual(independent.returncode, 0, independent.stderr)
        self.assertEqual(correlated.returncode, 0, correlated.stderr)
        self.assertEqual(run("--monte-carlo", "--correlated-draws").stdout, correlated.stdout)
        self.assertEqual(
            run("--monte-carlo", "--shaft-tilt-correlations", "0,0.5,0.9").stdout,
            correlated.stdout,
        )
        self.assertTrue(correlated.stdout.startswith(independent.stdout))
        section = correlated.stdout[len(independent.stdout):]
        self.assertIn("descriptive analysis", section)
        self.assertIn("analysis inputs, not measurements", section)
        self.assertIn("#216", section)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, correlated.stdout)
        header, *rows = parse_sweep_table(section)
        self.assertEqual(header, [
            "Correlation (input)", "In 11-15 deg window", "Unreachable",
            "Min", "Q1", "Median", "Q3", "Max",
        ])
        self.assertEqual(rows, [
            ["0", "3035/10000 (30.35%)", "0/10000", "0.17", "11.98", "15.10", "18.59", "36.76"],
            ["0.5", "3213/10000 (32.13%)", "0/10000", "1.10", "12.28", "15.19", "18.15", "32.10"],
            ["0.9", "3489/10000 (34.89%)", "0/10000", "4.37", "12.55", "15.17", "17.77", "27.66"],
        ])
        baseline = independent.stdout.split("\nMitigated Monte Carlo reach", 1)[0]
        self.assertEqual(rows[0][3:], parse_sweep_table(baseline)[-1])

    def test_monte_carlo_correlated_draws_custom_negative_and_boundary_inputs(self):
        independent = run("--monte-carlo")
        out = run("--monte-carlo", "--shaft-tilt-correlations", "-1,-0.9,-0.5,-0,0.5,1")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.startswith(independent.stdout))
        _, *rows = parse_sweep_table(out.stdout[len(independent.stdout):])
        self.assertEqual([row[0] for row in rows], ["-1", "-0.9", "-0.5", "0", "0.5", "1"])
        # -0 normalizes to 0 and reproduces the independent case.
        self.assertEqual(
            rows[3],
            ["0", "3035/10000 (30.35%)", "0/10000", "0.17", "11.98", "15.10", "18.59", "36.76"],
        )
        # Positive correlation narrows the unmitigated spread; negative correlation widens it.
        iqrs = [float(row[6]) - float(row[4]) for row in rows]
        self.assertGreater(iqrs[0], iqrs[3])
        self.assertGreater(iqrs[1], iqrs[3])
        self.assertLess(iqrs[4], iqrs[3])
        self.assertLess(iqrs[5], iqrs[3])
        # Combining --correlated-draws with --shaft-tilt-correlations uses the explicit list.
        combined = run("--monte-carlo", "--correlated-draws",
                       "--shaft-tilt-correlations", "-0.5,0,0.5")
        self.assertEqual(combined.returncode, 0, combined.stderr)
        _, *combined_rows = parse_sweep_table(combined.stdout[len(independent.stdout):])
        self.assertEqual(combined_rows, [rows[2], rows[3], rows[4]])

    def test_monte_carlo_correlated_draws_labels_preserve_input_precision(self):
        out = run("--monte-carlo", "--shaft-tilt-correlations", "0.9999999,1")
        self.assertEqual(out.returncode, 0, out.stderr)
        section = out.stdout.split("\nCorrelated Monte Carlo reach", 1)[1]
        _, *rows = parse_sweep_table(section)
        self.assertEqual([row[0] for row in rows], ["0.9999999", "1"])

    def test_monte_carlo_correlated_draws_statistics_and_mitigated_invariance(self):
        mod = load_module()
        nominal = mod.read_inputs(sweep=False, pad_tilt=True)
        target_y = mod.front_y(nominal, mod.TUNED_SWING_MIN)
        tilt = max(mod.PAD_TILTS)
        axes = (
            ("Shaft offset (mm)", -1.0, 1.0),
            ("Foam thickness (mm)", 0.0, 1.0),
            ("Remaining felt after compression (mm)", min(mod.COMPRESSED_FELT_THICKNESSES), nominal["felt"]),
            ("Pad tilt edge (deg)", -tilt, tilt),
            ("Plate protrusion offset (mm)", -1.0, 1.0),
            ("Upper rest-angle error (deg)", min(mod.SEATING_ERRORS), max(mod.SEATING_ERRORS)),
        )
        base_draws = mod.monte_carlo_draws(axes)
        self.assertEqual(mod.monte_carlo_draws(axes, shaft_tilt_corr=0.0), base_draws)
        base_mitigated = [
            mod.combined_reach(nominal, target_y, *inputs, cancel_seating=True)["req_swing"]
            for inputs in base_draws
        ]
        for target_corr in (-1.0, -0.9, -0.5, 0.5, 0.9, 1.0):
            with self.subTest(corr=target_corr):
                draws = mod.monte_carlo_draws(axes, shaft_tilt_corr=target_corr)
                shafts = [row[0] for row in draws]
                tilts = [row[3] for row in draws]
                self.assertTrue(all(-1.0 <= value <= 1.0 for value in shafts))
                # Other five axes stay bit-for-bit identical to the base draws.
                for idx in (1, 2, 3, 4, 5):
                    self.assertEqual([row[idx] for row in draws], [row[idx] for row in base_draws])
                emp_corr = correlation(shafts, tilts)
                if abs(target_corr) == 1.0:
                    self.assertAlmostEqual(emp_corr, target_corr, places=12)
                else:
                    self.assertAlmostEqual(emp_corr, target_corr, delta=0.025)
                # Marginal distribution of shaft offset remains U(-1, 1).
                self.assertAlmostEqual(mean(shafts), 0.0, delta=0.03)
                self.assertAlmostEqual(stdev(shafts), 1.0 / sqrt(3.0), delta=0.03)
                # #216 seating cancellation removes shaft offset, so mitigated swings stay identical.
                mitigated = [
                    mod.combined_reach(nominal, target_y, *inputs, cancel_seating=True)["req_swing"]
                    for inputs in draws
                ]
                self.assertEqual(mitigated, base_mitigated)

    def test_monte_carlo_correlated_draws_rejects_invalid_inputs(self):
        cases = [
            ("--correlated-draws",),
            ("--correlated-draws", "--sweep"),
            ("--correlated-draws", "--worst-corner"),
            ("--shaft-tilt-correlations", "0.5"),
            ("--shaft-tilt-correlations", "0.5", "--sweep"),
            ("--monte-carlo", "--correlated-draws", "--worst-corner"),
            ("--monte-carlo", "--correlated-draws", "--swing", "12"),
            ("--monte-carlo", "--correlated-draws", "--foam-tapes", "0"),
            ("--monte-carlo", "--shaft-tilt-correlations", "0.5", "--swing", "12"),
        ]
        cases.extend(
            ("--monte-carlo", "--shaft-tilt-correlations", value)
            for value in (
                "", "0,", "-1.5", "1.5", "-1.00000000000000001", "1.00000000000000001",
                "nan", "inf", "-inf", "1e999", "1e-999", "abc",
            )
        )
        for args in cases:
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_monte_carlo_tolerance_axes_reproducible_and_preserves_baseline(self):
        independent = run("--monte-carlo")
        extended = run("--monte-carlo", "--tolerance-axes")
        self.assertEqual(independent.returncode, 0, independent.stderr)
        self.assertEqual(extended.returncode, 0, extended.stderr)
        self.assertEqual(run("--monte-carlo", "--tolerance-axes").stdout, extended.stdout)
        self.assertEqual(
            run(
                "--monte-carlo",
                "--horn-tolerances", "-0.5,-0.25,0,0.25,0.5",
                "--tape-thicknesses", "0.8,0.9,1,1.1,1.2",
            ).stdout,
            extended.stdout,
        )
        self.assertTrue(extended.stdout.startswith(independent.stdout))
        section = extended.stdout[len(independent.stdout):]
        self.assertIn("descriptive analysis", section)
        self.assertIn("analysis inputs, not measurements", section)
        self.assertIn("#416", section)
        self.assertIn("#424", section)
        self.assertIn("#216", section)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, extended.stdout)
        ext_unmitigated, heading, ext_mitigated = section.partition(
            "\nMitigated extended Monte Carlo reach"
        )
        self.assertTrue(heading)
        self.assertIn("Seed 351, 10000 draws", ext_unmitigated)
        self.assertIn("Inside the 11-15 deg tuning window: 2922/10000 draws (29.22%)", ext_unmitigated)
        self.assertIn("Unreachable target: 1/10000 draws", ext_unmitigated)
        self.assertEqual(parse_sweep_table(ext_unmitigated), [
            ["Axis", "Minimum", "Maximum"],
            ["Shaft offset (mm)", "-1", "1"],
            ["Foam thickness (mm)", "0", "1"],
            ["Remaining felt after compression (mm)", "1", "2"],
            ["Pad tilt edge (deg)", "-1", "1"],
            ["Plate protrusion offset (mm)", "-1", "1"],
            ["Upper rest-angle error (deg)", "-3", "3"],
            ["Horn length tolerance (mm)", "-0.5", "0.5"],
            ["Adhesive tape thickness (mm)", "0.8", "1.2"],
            ["Min", "Q1", "Median", "Q3", "Max"],
            ["0.75", "11.85", "15.13", "18.69", "39.83"],
        ])
        self.assertIn("Inside the 11-15 deg tuning window: 3888/10000 draws (38.88%)", ext_mitigated)
        self.assertIn("Unreachable target: 0/10000 draws", ext_mitigated)
        self.assertEqual(parse_sweep_table(ext_mitigated), [
            ["Min", "Q1", "Median", "Q3", "Max"],
            ["1.83", "10.38", "12.98", "15.67", "28.48"],
        ])

    def test_monte_carlo_tolerance_axes_at_nominal_matches_existing_distribution(self):
        independent = run("--monte-carlo")
        nominal_ext = run("--monte-carlo", "--horn-tolerances", "-0", "--tape-thicknesses", "1")
        self.assertEqual(independent.returncode, 0, independent.stderr)
        self.assertEqual(nominal_ext.returncode, 0, nominal_ext.stderr)
        self.assertEqual(
            run("--monte-carlo", "--tolerance-axes", "--horn-tolerances", "0", "--tape-thicknesses", "1").stdout,
            nominal_ext.stdout,
        )
        base_unmit, _, base_mit = independent.stdout.partition("\nMitigated Monte Carlo reach")
        ext_section = nominal_ext.stdout[len(independent.stdout):]
        ext_unmit, _, ext_mit = ext_section.partition("\nMitigated extended Monte Carlo reach")
        self.assertIn("Inside the 11-15 deg tuning window: 3035/10000 draws (30.35%)", ext_unmit)
        self.assertIn("Unreachable target: 0/10000 draws", ext_unmit)
        self.assertEqual(parse_sweep_table(ext_unmit)[-2:], parse_sweep_table(base_unmit)[-2:])
        self.assertEqual(parse_sweep_table(ext_unmit)[7:9], [
            ["Horn length tolerance (mm)", "0", "0"],
            ["Adhesive tape thickness (mm)", "1", "1"],
        ])
        self.assertIn("Inside the 11-15 deg tuning window: 3973/10000 draws (39.73%)", ext_mit)
        self.assertIn("Unreachable target: 0/10000 draws", ext_mit)
        self.assertEqual(parse_sweep_table(ext_mit), parse_sweep_table(base_mit))

        # Varying tape thickness alone changes unmitigated reach, while #216 cancels it.
        tape_only = run("--monte-carlo", "--horn-tolerances", "0")
        self.assertEqual(tape_only.returncode, 0, tape_only.stderr)
        tape_unmit, _, tape_mit = tape_only.stdout[len(independent.stdout):].partition(
            "\nMitigated extended Monte Carlo reach"
        )
        self.assertNotEqual(parse_sweep_table(tape_unmit)[-1], parse_sweep_table(base_unmit)[-1])
        self.assertIn("Inside the 11-15 deg tuning window: 3973/10000 draws (39.73%)", tape_mit)
        self.assertEqual(parse_sweep_table(tape_mit), parse_sweep_table(base_mit))

        # Varying horn tolerance alone changes both unmitigated and #216 mitigated reach,
        # and gives the same #216 mitigated distribution as the full 8-axis study.
        horn_only = run("--monte-carlo", "--tape-thicknesses", "1")
        self.assertEqual(horn_only.returncode, 0, horn_only.stderr)
        _, _, horn_mit = horn_only.stdout[len(independent.stdout):].partition(
            "\nMitigated extended Monte Carlo reach"
        )
        self.assertIn("Inside the 11-15 deg tuning window: 3888/10000 draws (38.88%)", horn_mit)
        self.assertEqual(parse_sweep_table(horn_mit), [
            ["Min", "Q1", "Median", "Q3", "Max"],
            ["1.83", "10.38", "12.98", "15.67", "28.48"],
        ])

    def test_monte_carlo_tolerance_axes_combines_with_correlated_draws(self):
        correlated = run("--monte-carlo", "--correlated-draws")
        combined = run("--monte-carlo", "--correlated-draws", "--tolerance-axes")
        self.assertEqual(correlated.returncode, 0, correlated.stderr)
        self.assertEqual(combined.returncode, 0, combined.stderr)
        self.assertTrue(combined.stdout.startswith(correlated.stdout))
        _, heading, corr_ext = combined.stdout.partition("\nCorrelated extended Monte Carlo reach")
        self.assertTrue(heading)
        header, *rows = parse_sweep_table(corr_ext)
        self.assertEqual(header, [
            "Correlation (input)", "In 11-15 deg window", "Unreachable",
            "Min", "Q1", "Median", "Q3", "Max",
        ])
        self.assertEqual(rows, [
            ["0", "2922/10000 (29.22%)", "1/10000", "0.75", "11.85", "15.13", "18.69", "39.83"],
            ["0.5", "3155/10000 (31.55%)", "0/10000", "1.81", "12.19", "15.15", "18.24", "35.72"],
            ["0.9", "3388/10000 (33.88%)", "0/10000", "3.67", "12.45", "15.16", "17.99", "30.14"],
        ])
        # Holding both tolerance axes at nominal reproduces the 6-axis correlated table exactly.
        nominal_corr = run(
            "--monte-carlo", "--correlated-draws",
            "--horn-tolerances", "0", "--tape-thicknesses", "1",
        )
        self.assertEqual(nominal_corr.returncode, 0, nominal_corr.stderr)
        base_corr = correlated.stdout.split("\nCorrelated Monte Carlo reach", 1)[1]
        nom_corr_ext = nominal_corr.stdout.split("\nCorrelated extended Monte Carlo reach", 1)[1]
        self.assertEqual(parse_sweep_table(nom_corr_ext), parse_sweep_table(base_corr))

    def test_monte_carlo_tolerance_axes_draws_and_validation(self):
        mod = load_module()
        nominal = mod.read_inputs(sweep=False, pad_tilt=True)
        target_y = mod.front_y(nominal, mod.TUNED_SWING_MIN)
        tilt = max(mod.PAD_TILTS)
        axes = (
            ("Shaft offset (mm)", -1.0, 1.0),
            ("Foam thickness (mm)", 0.0, 1.0),
            ("Remaining felt after compression (mm)", min(mod.COMPRESSED_FELT_THICKNESSES), nominal["felt"]),
            ("Pad tilt edge (deg)", -tilt, tilt),
            ("Plate protrusion offset (mm)", -1.0, 1.0),
            ("Upper rest-angle error (deg)", min(mod.SEATING_ERRORS), max(mod.SEATING_ERRORS)),
        )
        extra_axes = (
            ("Horn length tolerance (mm)", -0.5, 0.5),
            ("Adhesive tape thickness (mm)", 0.8, 1.2),
        )
        base_draws = mod.monte_carlo_draws(axes)
        ext_draws = mod.monte_carlo_draws(axes, extra_axes=extra_axes)
        self.assertEqual(len(ext_draws), len(base_draws))
        # First six axes remain bit-for-bit identical to the 6-axis base draws.
        self.assertEqual([row[:6] for row in ext_draws], base_draws)
        horns = [row[6] for row in ext_draws]
        tapes = [row[7] for row in ext_draws]
        self.assertTrue(all(-0.5 <= value <= 0.5 for value in horns))
        self.assertTrue(all(0.8 <= value <= 1.2 for value in tapes))
        self.assertAlmostEqual(mean(horns), 0.0, delta=0.02)
        self.assertAlmostEqual(stdev(horns), 0.5 / sqrt(3.0), delta=0.02)
        self.assertAlmostEqual(mean(tapes), 1.0, delta=0.01)
        self.assertAlmostEqual(stdev(tapes), 0.2 / sqrt(3.0), delta=0.01)
        # Nominal extra axes reproduce every draw's required swing bit-for-bit.
        nominal_draws = mod.monte_carlo_draws(
            axes,
            extra_axes=(("Horn length tolerance (mm)", 0.0, 0.0), ("Adhesive tape thickness (mm)", 1.0, 1.0)),
        )
        for cancel_seating in (False, True):
            base_swings = [
                mod.combined_reach(nominal, target_y, *inputs, cancel_seating=cancel_seating)["req_swing"]
                for inputs in base_draws
            ]
            nom_swings = [
                mod.combined_reach(
                    nominal, target_y, *inputs[:6], inputs[6], inputs[7] - mod.NOMINAL_TAPE_THICKNESS,
                    cancel_seating=cancel_seating,
                )["req_swing"]
                for inputs in nominal_draws
            ]
            self.assertEqual(nom_swings, base_swings)
        # Direct validation of invalid inputs.
        for kwargs in (
            {"horn_tolerances": ()},
            {"tape_thicknesses": ()},
            {"horn_tolerances": (-26.0, 0.0)},
            {"horn_tolerances": (float("nan"),)},
            {"tape_thicknesses": (-0.1, 1.0)},
            {"tape_thicknesses": (float("inf"),)},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    mod.print_monte_carlo(nominal, (-1.0, 1.0), (0.0, 1.0), (-1.0, 1.0), **kwargs)
        with self.assertRaises(ValueError):
            mod.print_monte_carlo(
                dict(nominal, shaft_y=1e308), (-1.0, 1.0), (0.0, 1.0), (-1.0, 1.0),
                horn_tolerances=(0.0,), tape_thicknesses=(1e308,),
            )

    def test_monte_carlo_tolerance_axes_rejects_invalid_inputs(self):
        cases = [
            ("--tolerance-axes",),
            ("--tolerance-axes", "--sweep"),
            ("--tolerance-axes", "--worst-corner"),
            ("--tolerance-axes", "--horn-tolerance-sweep"),
            ("--tolerance-axes", "--tape-tolerance-sweep"),
            ("--monte-carlo", "--tolerance-axes", "--worst-corner"),
            ("--monte-carlo", "--tolerance-axes", "--sweep"),
            ("--monte-carlo", "--tolerance-axes", "--swing", "12"),
            ("--monte-carlo", "--tolerance-axes", "--foam-tapes", "0"),
            ("--monte-carlo", "--tolerance-axes", "--horn-tolerance-sweep"),
            ("--monte-carlo", "--tolerance-axes", "--tape-tolerance-sweep"),
            ("--monte-carlo", "--horn-tolerances", "0", "--swing", "12"),
            ("--monte-carlo", "--tape-thicknesses", "1", "--swing", "12"),
            ("--monte-carlo", "--horn-tolerances", "0", "--foam-tapes", "0"),
            ("--monte-carlo", "--tape-thicknesses", "1", "--foam-tapes", "0"),
        ]
        cases.extend(
            ("--monte-carlo", "--horn-tolerances", value)
            for value in ("", "0,", "nan", "inf", "-inf", "1e999", "abc", "-26", "-30", "0,-26")
        )
        cases.extend(
            ("--monte-carlo", "--tape-thicknesses", value)
            for value in ("", "1,", "-0.1", "-0.1,1", "nan", "inf", "-inf", "1e999", "1e-999", "abc")
        )
        for args in cases:
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_documented_nominals(self):
        out = run()
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        # docs/LIGHT_SWITCH.md: 37 - (26 cos45 + 7) = about 11.6, 2.6 / 1.4 clear
        self.assertIn("closest to wall at rest: 11.62", text)
        self.assertIn("flat-face clearance: 2.62", text)
        self.assertIn("tilted-half clearance: 1.42", text)
        self.assertIn("swing 11 deg: 1.75", text)  # doc: about 1.75 mm by about 11 deg
        self.assertIn("tangential force at pad centre (T/R, along the arc): 6.8 N", text)  # doc: about 6.8 N
        self.assertIn("shaft_y (shaft distance from wall) +1 mm", text)
        self.assertIn("not a tolerance", text)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, text)

    def test_single_input_mode_does_not_require_sweep_cad_parameter(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "tools" / SCRIPT.name
            script.parent.mkdir()
            script.write_text(SCRIPT.read_text())
            cad = root / "cad" / "light_switch"
            cad.mkdir(parents=True)
            (cad / "wall_bracket.scad").write_text("shaft_y = 37;\n")
            (cad / "arm_two_spoke.scad").write_text("spoke_angle = 45;\npad_radius = 26;\npad_r = 5;\n")
            command = [sys.executable, "-I", str(script)]
            original = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(original.returncode, 0, original.stderr)
            self.assertEqual(original.stdout, run().stdout)
            sweep = subprocess.run([*command, "--sweep"], capture_output=True, text=True)
            self.assertEqual(sweep.returncode, 2)
            self.assertIn("cannot read shaft_offset_y", sweep.stderr)

    def test_force_quantities_are_distinct_and_discrepancy_shown(self):
        text = run().stdout  # swing 11 deg -> spoke angle 34 deg, T = 1.8 kg cm, R = 26 mm
        self.assertIn("projection on the wall direction (x sin phi), not the contact force: 3.8 N", text)
        self.assertIn("projection along the rocker face (x cos phi): 5.6 N", text)
        self.assertIn("frictionless (T/(R sin phi); contact force acts along the face normal): 12.1 N", text)
        self.assertIn("mu NOT measured, illustration only: mu 0.3: 7.6 N, mu 0.5: 6.1 N, mu 1: 4.1 N", text)
        # docs/LIGHT_SWITCH.md's 5.5 N is not reproduced as a wall-directed projection and is not hidden
        self.assertIn("would need phi = 54 deg, above the rest angle 45", text)
        self.assertIn("along-face projection at phi = 36 deg (swing 9 deg)", text)
        self.assertIn("unreconciled, not confirmed or replaced here", text)
        # the projection depends on the swing: 4.4 N at first contact (swing 5 deg, phi 40)
        self.assertIn("projection on the wall direction (x sin phi), not the contact force: 4.4 N", run("--swing", "5").stdout)

    def test_shift_matches_derivative(self):
        text = run().stdout
        self.assertIn("rest pad-to-flat-face clearance: 3.62 (+1.00)", text)  # d/d shaft_y = 1
        self.assertIn("clearance: 1.91 (-0.71)", text)  # d/d pad_radius = -cos45
        self.assertIn("spoke_angle +1 deg:\n  rest pad-to-flat-face clearance: 2.94 (+0.32)", text)

    def test_invalid(self):
        for opt in ("--delta", "--delta-deg", "--swing"):
            for bad in ("0", "-1", "abc", "nan", "inf"):
                result = run(opt, bad)
                self.assertEqual(result.returncode, 2, (opt, bad))
                self.assertIn("INVALID", result.stderr + result.stdout)

    def test_sweep_default_table_and_discrepancy_preserved(self):
        out = run("--sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        rows = parse_sweep_table(text)
        # Default grid: 3 shaft_off x 3 foam x 3 print x 3 torque = 81 rows.
        self.assertEqual(len(rows), 81)
        by_key = {tuple(row[:4]): row[4:] for row in rows}
        # Nominal combination matches single-input geometry and 3.8 N wall-direction projection.
        self.assertEqual(
            by_key[("0", "0", "0", "1")],
            ["2.62", "1.42", "4.60", "11.00", "yes", "3.80"],
        )
        # 1 mm foam tape alone pushes required swing slightly past 15 deg for nominal 1.75 mm depth.
        self.assertEqual(
            by_key[("0", "1", "0", "1")],
            ["3.62", "2.42", "8.13", "15.17", "no", "3.38"],
        )
        # 0.5 mm foam tape lands inside the existing 11-15 deg range.
        self.assertEqual(
            by_key[("0", "0.5", "0", "1")],
            ["3.12", "1.92", "6.33", "13.02", "yes", "3.60"],
        )
        # +1 mm shaft offset with -0.5 mm print tolerance eliminates tilted-half rest clearance.
        self.assertEqual(
            by_key[("+1", "0", "-0.5", "1")],
            ["1.12", "-0.08", "-0.26", "5.47", "no", "4.32"],
        )
        # Count of combinations inside the existing 11-15 deg tuning range.
        in_range = sum(1 for row in rows if row[8] == "yes")
        self.assertEqual(in_range, 27)
        self.assertIn("Summary: 27 / 81 combinations keep required swing inside the existing 11-15 deg tuning range.", text)
        # Discrepancy with legacy 5.5 N figure is preserved, not reconciled.
        self.assertIn("not the contact normal force", text)
        self.assertIn("At nominal torque (scale 1), docs/LIGHT_SWITCH.md quotes", text)
        self.assertIn("would need phi = 54 deg, above the rest angle 45", text)
        self.assertIn("along-face projection at phi = 36 deg (swing 9 deg)", text)
        self.assertIn("unreconciled, not confirmed or replaced here", text)
        self.assertIn("not a tolerance", text)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, text)

    def test_sweep_individual_axes_and_negative_list_cli(self):
        # Verify both space-separated negative lists and = syntax work.
        out = run(
            "--sweep",
            "--shaft-offsets", "-1,0,1",
            "--foam-tapes", "0",
            "--print-tols=-0.5,0,0.5",
            "--torque-scales", "0.8,1,1.2",
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual(len(rows), 27)
        by_key = {tuple(row[:4]): row[4:] for row in rows}
        # Torque scale changes wall_F linearly without altering geometry or tuned-range flag.
        self.assertEqual(by_key[("0", "0", "0", "0.8")], ["2.62", "1.42", "4.60", "11.00", "yes", "3.04"])
        self.assertEqual(by_key[("0", "0", "0", "1")],   ["2.62", "1.42", "4.60", "11.00", "yes", "3.80"])
        self.assertEqual(by_key[("0", "0", "0", "1.2")], ["2.62", "1.42", "4.60", "11.00", "yes", "4.56"])
        # +1 mm shaft offset moves shaft 1 mm closer to wall in the fixed cradle (same as -1 mm shaft_y).
        self.assertEqual(by_key[("+1", "0", "0", "1")], ["1.62", "0.42", "1.31", "7.24", "no", "4.16"])
        self.assertEqual(by_key[("-1", "0", "0", "1")], ["3.62", "2.42", "8.13", "15.17", "no", "3.38"])
        # Print tolerance shifts shaft-to-rocker spacing 1:1.
        self.assertEqual(by_key[("0", "0", "-0.5", "1")], ["2.12", "0.92", "2.93", "9.08", "no", "3.98"])
        self.assertEqual(by_key[("0", "0", "+0.5", "1")], ["3.12", "1.92", "6.33", "13.02", "yes", "3.60"])

    def test_sweep_tuned_range_boundaries_and_swing_option(self):
        # Exact upper boundary of 11-15 deg: foam = 26 * (cos(30) - cos(34)) = 0.961686... mm
        exact_15_foam = 26.0 * (cos(radians(30.0)) - cos(radians(34.0)))
        out = run(
            "--sweep",
            "--shaft-offsets", "0",
            "--foam-tapes", f"0,{exact_15_foam:.12f},{exact_15_foam + 0.02:.6f}",
            "--print-tols", "0",
            "--torque-scales", "1",
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual(rows[0][7:9], ["11.00", "yes"])
        self.assertEqual(rows[1][7:9], ["15.00", "yes"])
        self.assertEqual(rows[2][8], "no")

        # Using --swing 12 sets nominal target press depth at 12 deg while keeping 11-15 deg marker.
        out12 = run(
            "--sweep", "--swing", "12",
            "--shaft-offsets", "0", "--foam-tapes", "0", "--print-tols", "0", "--torque-scales", "1",
        )
        self.assertEqual(out12.returncode, 0, out12.stderr)
        row12 = parse_sweep_table(out12.stdout)[0]
        self.assertEqual(row12[7:9], ["12.00", "yes"])

    def test_sweep_rest_angle_offsets(self):
        out = run(
            "--sweep", "--rest-angle-offsets", "-1,0,1",
            "--shaft-offsets", "0", "--foam-tapes", "0", "--print-tols", "0", "--torque-scales", "1",
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        self.assertIn("Rest-angle model: effective spoke_angle = spoke_angle + rest_ang", text)
        rows = parse_sweep_table(text)
        self.assertEqual(len(rows), 3)
        by_rest = {row[4]: row for row in rows}
        # Nominal row is unchanged at rest offset 0.
        self.assertEqual(
            by_rest["0"][5:],
            ["2.62", "1.42", "4.60", "11.00", "yes", "3.80"],
        )
        # Required swing shifts 1:1 with the rest-angle offset; rest clearance
        # moves by 0.32 mm/deg at the nominal 45 deg rest angle.
        self.assertEqual(by_rest["+1"][5:9], ["2.94", "1.74", "5.60", "12.00"])
        self.assertEqual(by_rest["+1"][10], "3.80")
        self.assertEqual(by_rest["-1"][5:9], ["2.30", "1.10", "3.60", "10.00"])
        self.assertEqual(by_rest["-1"][9], "no")
        # A single rest offset adds the column with zeros while leaving the
        # default sweep rows and values unchanged.
        off = run("--sweep", "--rest-angle-offsets", "0")
        self.assertEqual(off.returncode, 0, off.stderr)
        off_rows = parse_sweep_table(off.stdout)
        default_rows = parse_sweep_table(run("--sweep").stdout)
        self.assertEqual(len(off_rows), 81)
        self.assertTrue(all(row[4] == "0" for row in off_rows))
        self.assertEqual([row[:4] + row[5:] for row in off_rows], default_rows)

    def test_sweep_rest_angle_stays_on_the_modelled_cosine_branch(self):
        for offsets in ("0,-46", "0,136", "1e308"):
            with self.subTest(offsets=offsets):
                out = run("--sweep", "--rest-angle-offsets", offsets)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID: --rest-angle-offsets", out.stderr)
                self.assertEqual(out.stdout, "")
        out = run("--sweep", "--rest-angle-offsets", "-45,135")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(len(parse_sweep_table(out.stdout)), 162)

    def test_seating_error_sweep_at_nominal_geometry(self):
        out = run("--seating-error-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("upper pad farther from the wall at rest and the lower pad closer", out.stdout)
        self.assertIn("1.75 mm of press depth", out.stdout)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual([row[0] for row in rows], ["-3", "-2", "-1", "0", "+1", "+2", "+3"])
        self.assertEqual(rows[3][1:], ["2.62", "1.42", "11.00"] * 2)
        self.assertEqual(rows[-1][1:], ["3.60", "2.40", "14.00", "1.68", "0.48", "8.00"])
        for upper_error, lower_error in zip(rows, reversed(rows)):
            self.assertEqual(upper_error[1:4], lower_error[4:7])

        out = run("--seating-error-sweep", "--swing", "13")
        self.assertEqual(out.returncode, 0, out.stderr)
        deeper_rows = parse_sweep_table(out.stdout)
        for row, deeper in zip(rows, deeper_rows):
            self.assertEqual(row[1:3] + row[4:6], deeper[1:3] + deeper[4:6])
            self.assertEqual(float(row[3]) + 2, float(deeper[3]))
            self.assertEqual(float(row[6]) + 2, float(deeper[6]))

    def test_spline_offset_sweep_combines_both_pads_and_shaft_offsets(self):
        out = run("--spline-offset-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("25 teeth assumed for the 9 g servo class", out.stdout)
        self.assertIn("360 / 25 = 14.4 deg", out.stdout)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["-1", "-1", "-0.38", "-1.58", "0.77", "8.76", "7.56", "29.57"],
            ["-1", "+1", "8.76", "7.56", "29.57", "-0.38", "-1.58", "0.77"],
            ["0", "-1", "-1.38", "-2.58", "-3.40", "7.76", "6.56", "25.40"],
            ["0", "+1", "7.76", "6.56", "25.40", "-1.38", "-2.58", "-3.40"],
            ["+1", "-1", "-2.38", "-3.58", "-7.16", "6.76", "5.56", "21.64"],
            ["+1", "+1", "6.76", "5.56", "21.64", "-2.38", "-3.58", "-7.16"],
        ])

    def test_spline_offset_sweep_custom_grid_and_unreachable_target(self):
        out = run("--spline-offset-sweep", "--shaft-offsets", "-1,0", "--swing", "45")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["-1", "-1", "-0.38", "-1.58", "n/a", "8.76", "7.56", "n/a"],
            ["-1", "+1", "8.76", "7.56", "n/a", "-0.38", "-1.58", "n/a"],
            ["0", "-1", "-1.38", "-2.58", "30.60", "7.76", "6.56", "59.40"],
            ["0", "+1", "7.76", "6.56", "59.40", "-1.38", "-2.58", "30.60"],
        ])

    def test_plate_protrusion_sweep_matches_same_signed_shaft_offsets(self):
        plate = run("--plate-protrusion-sweep")
        shaft = run("--sweep", "--foam-tapes", "0", "--print-tols", "0", "--torque-scales", "1")
        self.assertEqual(plate.returncode, 0, plate.stderr)
        self.assertEqual(shaft.returncode, 0, shaft.stderr)
        self.assertIn("U0-measured plate face", plate.stdout)
        self.assertIn("whole servo assembly toward the rocker", plate.stdout)
        rows = parse_sweep_table(plate.stdout)
        self.assertEqual(rows, [row[:1] + row[4:8] for row in parse_sweep_table(shaft.stdout)])
        self.assertEqual(rows, [
            ["-1", "3.62", "2.42", "8.13", "15.17"],
            ["0", "2.62", "1.42", "4.60", "11.00"],
            ["+1", "1.62", "0.42", "1.31", "7.24"],
        ])

    def test_plate_protrusion_sweep_custom_offsets_and_swing(self):
        out = run("--plate-protrusion-sweep", "--plate-offsets", "-10,-0.5,0,2", "--swing", "12")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["-10", "12.62", "11.42", "n/a", "n/a"],
            ["-0.5", "3.12", "1.92", "6.33", "14.08"],
            ["0", "2.62", "1.42", "4.60", "12.00"],
            ["+2", "0.62", "-0.58", "-1.79", "4.62"],
        ])

    def test_arm_radius_sweep_keeps_press_target_and_force_reference_fixed(self):
        out = run("--arm-radius-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("fixed 11 deg reference swing and nominal torque", out.stdout)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["24.00", "4.03", "2.83", "10.59", "18.91", "4.11"],
            ["25.00", "3.32", "2.12", "7.37", "14.56", "3.95"],
            ["26.00", "2.62", "1.42", "4.60", "11.00", "3.80"],
            ["27.00", "1.91", "0.71", "2.17", "7.97", "3.66"],
            ["28.00", "1.20", "0.00", "0.00", "5.34", "3.53"],
        ])

    def test_arm_radius_sweep_reports_reference_force_when_press_target_is_unreachable(self):
        out = run("--arm-radius-sweep", "--swing", "30")
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual(rows[0][4:], ["n/a", "1.90"])
        self.assertEqual(rows[2][4:], ["30.00", "1.76"])

    def test_asymmetric_pad_radius_sweep_at_nominal_geometry(self):
        out = run("--asymmetric-pad-radius-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("analysis inputs, not measurements", out.stdout)
        self.assertIn("Nominal pad_radius is 26 mm for both pads", out.stdout)
        self.assertIn("1.75 mm of press depth", out.stdout)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, out.stdout)
        for pad in ("upper", "lower"):
            for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)", "required swing (deg)"):
                self.assertIn(f"{pad} {metric}", out.stdout)
        rows = parse_sweep_table(out.stdout)
        nominal_pad = ["2.62", "1.42", "4.60", "11.00"]
        self.assertEqual(rows, [
            ["-2", "4.03", "2.83", "10.59", "18.91", *nominal_pad],
            ["-1", "3.32", "2.12", "7.37", "14.56", *nominal_pad],
            ["0", "2.62", "1.42", "4.60", "11.00", *nominal_pad],
            ["+1", "1.91", "0.71", "2.17", "7.97", *nominal_pad],
            ["+2", "1.20", "0.00", "0.00", "5.34", *nominal_pad],
        ])
        symmetric = parse_sweep_table(run("--arm-radius-sweep").stdout)
        self.assertEqual([row[1:5] for row in rows], [row[1:5] for row in symmetric])

    def test_asymmetric_pad_radius_sweep_custom_diffs_and_unreachable_target(self):
        out = run("--asymmetric-pad-radius-sweep", "--radius-diffs", "-25,-2,0,+1.5", "--swing", "30")
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = parse_sweep_table(out.stdout)
        lower_at_30 = ["2.62", "1.42", "4.60", "30.00"]
        self.assertEqual([row[0] for row in rows], ["-25", "-2", "0", "+1.5"])
        self.assertEqual(rows[0], ["-25", "20.29", "19.09", "n/a", "n/a", *lower_at_30])
        self.assertEqual(rows[1], ["-2", "4.03", "2.83", "10.59", "n/a", *lower_at_30])
        self.assertEqual(rows[2], ["0", *lower_at_30, *lower_at_30])
        self.assertEqual(rows[3][5:], lower_at_30)
        self.assertLess(float(rows[3][4]), 30.0)

    def test_asymmetric_pad_radius_sweep_rejects_invalid_inputs(self):
        mode = "--asymmetric-pad-radius-sweep"
        cases = [
            ("--radius-diffs", "0"),
            (mode, "--sweep"),
            (mode, "--arm-radius-sweep"),
            (mode, "--horn-flex-sweep"),
            (mode, "--worst-corner"),
            (mode, "--monte-carlo"),
            (mode, "--plate-offsets", "0"),
            (mode, "--delta", "1"),
            (mode, "--delta-deg", "1"),
            (mode, "--swing", "0"),
            (mode, "--swing", "46"),
        ]
        cases.extend((mode, "--radius-diffs", value)
                     for value in ("", "0,", "nan", "inf", "1e999", "-26", "-30", "0,-26"))
        for args in cases:
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_horn_tolerance_sweep_at_nominal_geometry(self):
        out = run("--horn-tolerance-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("analysis inputs, not measurements", out.stdout)
        self.assertIn("distinct from the #285 arm-radius redesign sweep", out.stdout)
        self.assertIn("pad_radius 26 mm", out.stdout)
        self.assertIn("1.75 mm of press depth", out.stdout)
        self.assertIn("at the required swing", out.stdout)
        self.assertIn("unreconciled", out.stdout)
        self.assertIn("2-4 N rocker force estimate remains unverified", out.stdout)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, out.stdout)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual(rows, [
            ["-0.5", "25.50", "2.97", "1.77", "5.94", "12.70", "3.70"],
            ["-0.25", "25.75", "2.79", "1.59", "5.26", "11.83", "3.75"],
            ["0", "26.00", "2.62", "1.42", "4.60", "11.00", "3.80"],
            ["+0.25", "26.25", "2.44", "1.24", "3.96", "10.20", "3.84"],
            ["+0.5", "26.50", "2.26", "1.06", "3.35", "9.43", "3.87"],
        ])
        # Nominal row matches both --arm-radius-sweep and the nominal --sweep row.
        radius_rows = parse_sweep_table(run("--arm-radius-sweep").stdout)
        self.assertEqual(rows[2][1:], radius_rows[2])
        nominal = run("--sweep", "--shaft-offsets", "0", "--foam-tapes", "0",
                      "--print-tols", "0", "--torque-scales", "1")
        self.assertEqual(nominal.returncode, 0, nominal.stderr)
        nominal_row, = parse_sweep_table(nominal.stdout)
        self.assertEqual(rows[2][2:], nominal_row[4:8] + nominal_row[9:])
        # At -1, 0, +1 mm, geometry matches #285 while wall force is evaluated at required swing.
        band = parse_sweep_table(run("--horn-tolerance-sweep", "--horn-tolerances", "-1,0,+1").stdout)
        self.assertEqual([row[1:6] for row in band], [row[:5] for row in radius_rows[1:4]])
        self.assertEqual([row[6] for row in band], ["3.58", "3.80", "3.94"])

    def test_horn_tolerance_sweep_custom_tolerances_swing_and_unreachable(self):
        out = run("--horn-tolerance-sweep", "--horn-tolerances", "-25,-2,-0,+2", "--swing", "30")
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual(rows, [
            ["-25", "1.00", "20.29", "19.09", "n/a", "n/a", "n/a"],
            ["-2", "24.00", "4.03", "2.83", "10.59", "n/a", "n/a"],
            ["0", "26.00", "2.62", "1.42", "4.60", "30.00", "1.76"],
            ["+2", "28.00", "1.20", "0.00", "0.00", "18.76", "2.79"],
        ])
        # Positive tolerance large enough to place the pad past the target at rest yields negative swing.
        past = run("--horn-tolerance-sweep", "--horn-tolerances=+5")
        self.assertEqual(past.returncode, 0, past.stderr)
        past_row, = parse_sweep_table(past.stdout)
        self.assertEqual(past_row[:2], ["+5", "31.00"])
        self.assertLess(float(past_row[5]), 0.0)
        self.assertGreater(float(past_row[6]), 0.0)

    def test_horn_tolerance_sweep_rejects_invalid_inputs(self):
        mode = "--horn-tolerance-sweep"
        tols = "--horn-tolerances"
        cases = [
            (tols, "0"),
            (tols, "0", "--sweep"),
            (tols, "0", "--arm-radius-sweep"),
            (tols, "0", "--horn-flex-sweep"),
            (mode, "--sweep"),
            (mode, "--arm-radius-sweep"),
            (mode, "--asymmetric-pad-radius-sweep"),
            (mode, "--horn-flex-sweep"),
            (mode, "--travel-scale-sweep"),
            (mode, "--worst-corner"),
            (mode, "--monte-carlo"),
            (mode, "--radius-diffs", "0"),
            (mode, "--horn-twists", "0"),
            (mode, "--plate-offsets", "0"),
            (mode, "--delta", "1"),
            (mode, "--delta-deg", "1"),
            (mode, "--swing", "0"),
            (mode, "--swing", "4"),
            (mode, "--swing", "46"),
        ]
        cases.extend(
            (mode, tols, value)
            for value in ("", "0,", "nan", "inf", "-inf", "1e999", "abc", "-26", "-30", "0,-26")
        )
        for args in cases:
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_horn_tolerance_options_preserve_horn_twists_abbreviation(self):
        expected = run("--horn-flex-sweep", "--horn-twists", "0,1")
        self.assertEqual(expected.returncode, 0, expected.stderr)
        for args in (("--horn-flex-sweep", "--horn-t", "0,1"),
                     ("--horn-flex-sweep", "--horn-t=0,1")):
            with self.subTest(args=args):
                out = run(*args)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(out.stdout, expected.stdout)
                self.assertEqual(out.stderr, expected.stderr)

    def test_print_horn_tolerance_sweep_validates_nominal_and_overflow(self):
        mod = load_module()
        nominal = mod.read_inputs()
        for bad_radius in (0.0, -1.0, float("nan"), float("inf")):
            with self.subTest(bad_radius=bad_radius):
                with self.assertRaises(ValueError):
                    mod.print_horn_tolerance_sweep(dict(nominal, pad_radius=bad_radius), 11.0, (0.0,))
        with self.assertRaises(ValueError):
            mod.print_horn_tolerance_sweep(nominal, 4.0, (0.0,))
        with self.assertRaises(ValueError):
            mod.print_horn_tolerance_sweep(nominal, 11.0, (-26.0,))

    def test_rocker_stiffness_sweep_scales_travel_after_first_touch(self):
        out = run("--rocker-stiffness-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("at the required swing", out.stdout)
        self.assertIn("2-4 N rocker force estimate remains unverified", out.stdout)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual(rows, [
            ["0.75", "1.32", "4.60", "9.31", "3.96"],
            ["1", "1.75", "4.60", "11.00", "3.80"],
            ["1.5", "2.63", "4.60", "14.63", "3.43"],
            ["2", "3.51", "4.60", "18.71", "3.01"],
        ])
        nominal = run("--sweep", "--shaft-offsets", "0", "--foam-tapes", "0",
                      "--print-tols", "0", "--torque-scales", "1")
        self.assertEqual(nominal.returncode, 0, nominal.stderr)
        nominal_row, = parse_sweep_table(nominal.stdout)
        self.assertEqual(rows[1][2:], nominal_row[6:8] + nominal_row[9:])

    def test_rocker_stiffness_custom_grid_and_unreachable_target(self):
        out = run("--rocker-stiffness-sweep", "--rocker-stiffness-scales", "2,1,0.75", "--swing", "45")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["2", "12.40", "4.60", "n/a", "n/a"],
            ["1", "6.20", "4.60", "45.00", "0.00"],
            ["0.75", "4.65", "4.60", "25.12", "2.31"],
        ])

    def test_rocker_stiffness_invalid_options(self):
        mode = "--rocker-stiffness-sweep"
        scales = "--rocker-stiffness-scales"
        cases = [(scales, "1"), (mode, "--sweep"), (mode, "--arm-radius-sweep"),
                 (mode, "--torque-scales", "1"), (mode, "--delta", "1"),
                 (mode, "--swing", "2"), (mode, "--swing", "50")]
        cases.extend((mode, scales, value) for value in ("", "1,", "0", "-1,1", "nan", "inf", "1.1e308"))
        for argv in cases:
            with self.subTest(argv=argv):
                out = run(*argv)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_travel_scale_sweep_default_multipliers_at_nominal_geometry(self):
        out = run("--travel-scale-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        self.assertIn("analysis inputs, not measurements", text)
        self.assertIn("nominal 1.75 mm required press travel", text)
        self.assertIn("not the contact normal force", text)
        self.assertIn("unreconciled, not confirmed or replaced here", text)
        self.assertIn("2-4 N rocker force estimate remains unverified", text)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, text)
        rows = parse_sweep_table(text)
        self.assertEqual(rows, [
            ["0.8", "1.40", "4.60", "9.64", "3.93"],
            ["1", "1.75", "4.60", "11.00", "3.80"],
            ["1.2", "2.11", "4.60", "12.41", "3.66"],
            ["1.5", "2.63", "4.60", "14.63", "3.43"],
        ])
        nominal = run("--sweep", "--shaft-offsets", "0", "--foam-tapes", "0",
                      "--print-tols", "0", "--torque-scales", "1")
        self.assertEqual(nominal.returncode, 0, nominal.stderr)
        nominal_row, = parse_sweep_table(nominal.stdout)
        self.assertEqual(rows[1][2:], nominal_row[6:8] + nominal_row[9:])
        stiffness = run("--rocker-stiffness-sweep")
        self.assertEqual(stiffness.returncode, 0, stiffness.stderr)
        stiffness_rows = parse_sweep_table(stiffness.stdout)
        self.assertEqual(rows[3], stiffness_rows[2])

    def test_travel_scale_sweep_custom_multipliers_and_unreachable_target(self):
        out = run("--travel-scale-sweep", "--travel-scales", "2,1,0.5", "--swing", "45")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["2", "12.40", "4.60", "n/a", "n/a"],
            ["1", "6.20", "4.60", "45.00", "0.00"],
            ["0.5", "3.10", "4.60", "16.74", "3.22"],
        ])
        out12 = run("--travel-scale-sweep", "--travel-scales", "0.8,1,1.25", "--swing", "12")
        self.assertEqual(out12.returncode, 0, out12.stderr)
        rows12 = parse_sweep_table(out12.stdout)
        self.assertEqual([row[0] for row in rows12], ["0.8", "1", "1.25"])
        self.assertEqual(rows12[1][2:4], ["4.60", "12.00"])
        self.assertLess(float(rows12[0][3]), 12.0)
        self.assertGreater(float(rows12[2][3]), 12.0)

    def test_travel_scale_sweep_invalid_options(self):
        mode = "--travel-scale-sweep"
        scales = "--travel-scales"
        cases = [
            (scales, "1"),
            (scales, "1", "--sweep"),
            (scales, "1", "--rocker-stiffness-sweep"),
            (mode, "--sweep"),
            (mode, "--rocker-stiffness-sweep"),
            (mode, "--torque-scale-sweep"),
            (mode, "--worst-corner"),
            (mode, "--monte-carlo"),
            (mode, "--torque-scales", "1"),
            (mode, "--rocker-stiffness-scales", "1"),
            (mode, "--delta", "1"),
            (mode, "--delta-deg", "1"),
            (mode, "--swing", "0"),
            (mode, "--swing", "2"),
            (mode, "--swing", "4.6"),
            (mode, "--swing", "50"),
        ]
        cases.extend(
            (mode, scales, value)
            for value in ("", "1,", "0", "-1", "-1,1", "nan", "inf", "1e-999", "1.1e308", "abc")
        )
        for argv in cases:
            with self.subTest(argv=argv):
                out = run(*argv)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_help_retains_h_option_abbreviation(self):
        out = run("--h")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout, run("--help").stdout)
        self.assertEqual(out.stderr, "")

    def test_correlated_options_preserve_legacy_abbreviations(self):
        cases = [(("--co",), ("--command-lag-sweep",))]
        cases.extend(
            (("--sweep", f"{option}=0"), ("--sweep", "--shaft-offsets=0"))
            for option in ("--sh", "--sha", "--shaf", "--shaft", "--shaft-")
        )
        for args, full_args in cases:
            with self.subTest(args=args):
                expected = run(*full_args)
                out = run(*args)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(out.stdout, expected.stdout)
                self.assertEqual(out.stderr, expected.stderr)

    def test_seating_fraction_sweep_default_grid(self):
        out = run("--seating-fraction-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        self.assertIn("descriptive analysis", text)
        self.assertIn("analysis inputs, not measurements", text)
        self.assertIn("default 81-row #207 grid", text)
        self.assertIn("1.75 mm", text)
        self.assertIn("#216 full seating cancellation", text)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, text)
        rows = parse_sweep_table(text)
        self.assertEqual(rows, [
            ["0", "5.47 to 22.70", "27/81 (33.33%)"],
            ["25", "6.79 to 19.31", "39/81 (48.15%)"],
            ["50", "8.15 to 16.30", "51/81 (62.96%)"],
            ["75", "9.55 to 13.55", "60/81 (74.07%)"],
            ["100", "11.00 to 11.00", "81/81 (100.00%)"],
        ])
        # 0% matches the unmitigated #207 baseline grid.
        baseline = parse_sweep_table(run("--sweep").stdout)
        baseline_swings = [float(row[7]) for row in baseline]
        baseline_in = sum(1 for row in baseline if row[8] == "yes")
        self.assertEqual(rows[0][1], f"{min(baseline_swings):.2f} to {max(baseline_swings):.2f}")
        self.assertEqual(rows[0][2], f"{baseline_in}/81 ({baseline_in / 81:.2%})")
        # 100% matches zero-tilt #216 full seating cancellation.
        pad_tilt_zero = parse_sweep_table(run("--pad-tilt-sweep").stdout)[0]
        self.assertEqual(rows[-1][1], pad_tilt_zero[-1])

    def test_seating_fraction_sweep_custom_fractions_swing_and_unreachable(self):
        out = run("--seating-fraction-sweep", "--seating-fractions", "-0,0.125,0.5,0.9999999,1",
                  "--swing", "12")
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual([row[0] for row in rows], ["0", "12.5", "50", "99.99999", "100"])
        self.assertEqual(rows[0], ["0", "6.35 to 24.20", "27/81 (33.33%)"])
        self.assertEqual(rows[2], ["50", "9.08 to 17.47", "51/81 (62.96%)"])
        self.assertEqual(rows[4], ["100", "12.00 to 12.00", "81/81 (100.00%)"])

        # Deeper target swing makes positive-displacement rows unreachable below 100%.
        deep = run("--seating-fraction-sweep", "--seating-fractions", "0,0.5,1", "--swing", "45")
        self.assertEqual(deep.returncode, 0, deep.stderr)
        self.assertEqual(parse_sweep_table(deep.stdout), [
            ["0", "25.44 to 45.00 (48/81 unreachable)", "0/81 (0.00%)"],
            ["50", "31.20 to 45.00 (48/81 unreachable)", "0/81 (0.00%)"],
            ["100", "45.00 to 45.00", "0/81 (0.00%)"],
        ])

    def test_seating_fraction_sweep_rejects_invalid_inputs(self):
        mode = "--seating-fraction-sweep"
        fractions = "--seating-fractions"
        cases = [
            (fractions, "0.5"),
            (fractions, "0.5", "--sweep"),
            (fractions, "0.5", "--pad-tilt-sweep"),
            (mode, "--sweep"),
            (mode, "--seating-error-sweep"),
            (mode, "--pad-tilt-sweep"),
            (mode, "--travel-scale-sweep"),
            (mode, "--worst-corner"),
            (mode, "--monte-carlo"),
            (mode, "--shaft-offsets", "0"),
            (mode, "--foam-tapes", "0"),
            (mode, "--print-tols", "0"),
            (mode, "--torque-scales", "1"),
            (mode, "--rest-angle-offsets", "0"),
            (mode, "--delta", "1"),
            (mode, "--delta-deg", "1"),
            (mode, "--swing", "0"),
            (mode, "--swing", "46"),
        ]
        cases.extend(
            (mode, fractions, value)
            for value in (
                "", "0,", "-0.1", "-0.1,0", "1.1", "1.00000000000000001",
                "nan", "inf", "-inf", "1e999", "1e-999", "abc",
            )
        )
        for argv in cases:
            with self.subTest(argv=argv):
                out = run(*argv)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_seating_fraction_options_preserve_seating_error_abbreviations(self):
        expected = run("--seating-error-sweep")
        self.assertEqual(expected.returncode, 0, expected.stderr)
        for option in ("--se", "--sea", "--seat", "--seati", "--seatin", "--seating", "--seating-"):
            with self.subTest(option=option):
                out = run(option)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(out.stdout, expected.stdout)
                self.assertEqual(out.stderr, expected.stderr)

    def test_sweep_rows_cancel_fraction_matches_cancel_seating(self):
        mod = load_module()
        nominal = mod.read_inputs(sweep=True)
        target_y = mod.front_y(nominal, mod.TUNED_SWING_MIN)
        args = (nominal, target_y, (-1.0, 0.0, 1.0), (0.0, 0.5, 1.0),
                (-0.5, 0.0, 0.5), (0.8, 1.0, 1.2))
        self.assertEqual(
            mod.sweep_rows(*args, cancel_fraction=0.0),
            mod.sweep_rows(*args, cancel_seating=False),
        )
        self.assertEqual(
            mod.sweep_rows(*args, cancel_fraction=1.0),
            mod.sweep_rows(*args, cancel_seating=True),
        )
        with self.assertRaises(ValueError):
            mod.sweep_rows(*args, cancel_seating=True, cancel_fraction=0.5)
        for bad in (-0.1, 1.1, float("nan"), float("inf")):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    mod.sweep_rows(*args, cancel_fraction=bad)

    def test_tape_tolerance_sweep_default_band_matches_existing_foam_case(self):
        out = run("--tape-tolerance-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        self.assertIn("analysis inputs framed as a manufacturing tolerance band", text)
        self.assertIn("not measurements", text)
        self.assertIn("distinct from the #228 foam ageing axis", text)
        self.assertIn("27-row #207 slice", text)
        self.assertIn("not a new criterion or threshold", text)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, text)
        rows = parse_sweep_table(text)
        self.assertEqual(rows, [
            ["0.8", "37.80", "3.42", "2.22", "7.40", "14.29", "8.33 to 21.56", "9/27 (33.33%)"],
            ["0.9", "37.90", "3.52", "2.32", "7.76", "14.73", "8.70 to 22.12", "9/27 (33.33%)"],
            ["1", "38.00", "3.62", "2.42", "8.13", "15.17", "9.08 to 22.70", "9/27 (33.33%)"],
            ["1.1", "38.10", "3.72", "2.52", "8.50", "15.62", "9.45 to 23.29", "9/27 (33.33%)"],
            ["1.2", "38.20", "3.82", "2.62", "8.87", "16.07", "9.84 to 23.89", "9/27 (33.33%)"],
        ])
        # Nominal 1 mm point matches the existing #228 / --sweep single-point foam case.
        foam_single = run("--sweep", "--shaft-offsets", "0", "--foam-tapes", "1",
                          "--print-tols", "0", "--torque-scales", "1")
        self.assertEqual(foam_single.returncode, 0, foam_single.stderr)
        foam_single_row, = parse_sweep_table(foam_single.stdout)
        self.assertEqual(rows[2][2:6], foam_single_row[4:8])
        # Nominal 1 mm grid range and in-window fraction match Option 1 (--sweep --foam-tapes 1).
        foam_grid = run("--sweep", "--foam-tapes", "1")
        self.assertEqual(foam_grid.returncode, 0, foam_grid.stderr)
        grid_rows = parse_sweep_table(foam_grid.stdout)
        grid_swings = [float(row[7]) for row in grid_rows]
        grid_in = sum(1 for row in grid_rows if row[8] == "yes")
        self.assertEqual(len(grid_rows), 27)
        self.assertEqual(rows[2][6], f"{min(grid_swings):.2f} to {max(grid_swings):.2f}")
        self.assertEqual(rows[2][7], f"{grid_in}/27 ({grid_in / 27:.2%})")

    def test_tape_tolerance_sweep_custom_thicknesses_swing_and_unreachable(self):
        out = run("--tape-tolerance-sweep", "--tape-thicknesses", "-0,0.5,0.98,1.5")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["0", "37.00", "2.62", "1.42", "4.60", "11.00", "5.47 to 17.47", "9/27 (33.33%)"],
            ["0.5", "37.50", "3.12", "1.92", "6.33", "13.02", "7.24 to 19.95", "9/27 (33.33%)"],
            ["0.98", "37.98", "3.60", "2.40", "8.06", "15.08", "9.00 to 22.58", "6/27 (22.22%)"],
            ["1.5", "38.50", "4.12", "2.92", "10.01", "17.47", "11.00 to 25.81", "6/27 (22.22%)"],
        ])
        deep = run("--tape-tolerance-sweep", "--tape-thicknesses", "0,1,4.5,6", "--swing", "12")
        self.assertEqual(deep.returncode, 0, deep.stderr)
        self.assertEqual(parse_sweep_table(deep.stdout), [
            ["0", "37.00", "2.62", "1.42", "4.60", "12.00", "6.35 to 18.68", "9/27 (33.33%)"],
            ["1", "38.00", "3.62", "2.42", "8.13", "16.30", "10.03 to 24.20", "9/27 (33.33%)"],
            ["4.5", "41.50", "7.12", "5.92", "24.17", "n/a", "27.56 to 37.99 (15/27 unreachable)", "0/27 (0.00%)"],
            ["6", "43.00", "8.62", "7.42", "37.89", "n/a", "n/a", "0/27 (0.00%)"],
        ])

    def test_tape_tolerance_sweep_rejects_invalid_inputs(self):
        mode = "--tape-tolerance-sweep"
        thicknesses = "--tape-thicknesses"
        cases = [
            (thicknesses, "1"),
            (thicknesses, "1", "--sweep"),
            (thicknesses, "1", "--felt-compression-sweep"),
            (thicknesses, "1", "--seating-fraction-sweep"),
            (mode, "--sweep"),
            (mode, "--felt-compression-sweep"),
            (mode, "--seating-fraction-sweep"),
            (mode, "--horn-tolerance-sweep"),
            (mode, "--pad-tilt-sweep"),
            (mode, "--worst-corner"),
            (mode, "--monte-carlo"),
            (mode, "--foam-tapes", "1"),
            (mode, "--shaft-offsets", "0"),
            (mode, "--print-tols", "0"),
            (mode, "--torque-scales", "1"),
            (mode, "--rest-angle-offsets", "0"),
            (mode, "--delta", "1"),
            (mode, "--delta-deg", "1"),
            (mode, "--swing", "0"),
            (mode, "--swing", "4"),
            (mode, "--swing", "46"),
        ]
        cases.extend(
            (mode, thicknesses, value)
            for value in ("", "1,", "-0.1", "-0.1,1", "nan", "inf", "-inf", "1e999", "1e-999", "abc")
        )
        for argv in cases:
            with self.subTest(argv=argv):
                out = run(*argv)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_print_tape_tolerance_sweep_validates_nominal_and_inputs(self):
        mod = load_module()
        nominal = mod.read_inputs(sweep=True)
        for bad_radius in (0.0, -1.0, float("nan"), float("inf")):
            with self.subTest(bad_radius=bad_radius):
                with self.assertRaises(ValueError):
                    mod.print_tape_tolerance_sweep(
                        dict(nominal, pad_radius=bad_radius), 11.0, (-1.0, 0.0, 1.0),
                        (-0.5, 0.0, 0.5), (0.8, 1.0, 1.2), (1.0,),
                    )
        for bad_shaft_y in (float("nan"), float("inf")):
            with self.subTest(bad_shaft_y=bad_shaft_y):
                with self.assertRaises(ValueError):
                    mod.print_tape_tolerance_sweep(
                        dict(nominal, shaft_y=bad_shaft_y), 11.0, (-1.0, 0.0, 1.0),
                        (-0.5, 0.0, 0.5), (0.8, 1.0, 1.2), (1.0,),
                    )
        with self.assertRaises(ValueError):
            mod.print_tape_tolerance_sweep(
                nominal, 4.0, (-1.0, 0.0, 1.0), (-0.5, 0.0, 0.5), (0.8, 1.0, 1.2), (1.0,),
            )
        for bad_tape in (-0.1, float("nan"), float("inf")):
            with self.subTest(bad_tape=bad_tape):
                with self.assertRaises(ValueError):
                    mod.print_tape_tolerance_sweep(
                        nominal, 11.0, (-1.0, 0.0, 1.0), (-0.5, 0.0, 0.5), (0.8, 1.0, 1.2), (bad_tape,),
                    )
        with self.assertRaises(ValueError):
            mod.print_tape_tolerance_sweep(
                dict(nominal, shaft_y=1e308), 11.0, (-1.0, 0.0, 1.0), (-0.5, 0.0, 0.5), (0.8, 1.0, 1.2), (1e308,),
            )

    def test_thickness_stack_sweep_default_grid_and_edges_match_existing_studies(self):
        out = run("--thickness-stack-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        self.assertIn("stated analysis inputs, not measurements", text)
        self.assertIn("#228/#424", text)
        self.assertIn("#261", text)
        self.assertIn("not the contact normal force", text)
        self.assertIn("unreconciled, not confirmed or replaced here", text)
        self.assertIn(
            "Favourable end (tape 0 mm, felt 2 mm): rest flat 2.62 mm, "
            "rest tilted 1.42 mm, required swing 11.00 deg.",
            text,
        )
        self.assertIn(
            "Adverse end (tape 1.2 mm, felt 1 mm): rest flat 4.82 mm, "
            "rest tilted 3.62 mm, required swing 21.02 deg.",
            text,
        )
        self.assertIn(
            "Rest clearance stacking: tape 1.20 mm + felt 1.00 mm = combined 2.20 mm",
            text,
        )
        self.assertIn(
            "Required swing stacking: tape 5.07 deg + felt 4.17 deg = linear sum 9.24 deg "
            "vs combined 10.02 deg (nonlinear stacking 0.78 deg).",
            text,
        )
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, text)
        rows = parse_sweep_table(text)
        self.assertEqual(rows, [
            ["0", "2", "0.00", "2.62", "1.42", "4.60", "11.00", "0.00", "3.80"],
            ["0", "1.5", "0.50", "3.12", "1.92", "6.33", "13.02", "2.02", "3.60"],
            ["0", "1", "1.00", "3.62", "2.42", "8.13", "15.17", "4.17", "3.38"],
            ["0.25", "2", "0.25", "2.87", "1.67", "5.46", "12.00", "1.00", "3.70"],
            ["0.25", "1.5", "0.75", "3.37", "2.17", "7.22", "14.08", "3.08", "3.49"],
            ["0.25", "1", "1.25", "3.87", "2.67", "9.06", "16.30", "5.30", "3.26"],
            ["0.5", "2", "0.50", "3.12", "1.92", "6.33", "13.02", "2.02", "3.60"],
            ["0.5", "1.5", "1.00", "3.62", "2.42", "8.13", "15.17", "4.17", "3.38"],
            ["0.5", "1", "1.50", "4.12", "2.92", "10.01", "17.47", "6.47", "3.14"],
            ["0.8", "2", "0.80", "3.42", "2.22", "7.40", "14.29", "3.29", "3.47"],
            ["0.8", "1.5", "1.30", "3.92", "2.72", "9.25", "16.53", "5.53", "3.24"],
            ["0.8", "1", "1.80", "4.42", "3.22", "11.18", "18.93", "7.93", "2.98"],
            ["0.9", "2", "0.90", "3.52", "2.32", "7.76", "14.73", "3.73", "3.42"],
            ["0.9", "1.5", "1.40", "4.02", "2.82", "9.63", "16.99", "5.99", "3.19"],
            ["0.9", "1", "1.90", "4.52", "3.32", "11.58", "19.44", "8.44", "2.93"],
            ["1", "2", "1.00", "3.62", "2.42", "8.13", "15.17", "4.17", "3.38"],
            ["1", "1.5", "1.50", "4.12", "2.92", "10.01", "17.47", "6.47", "3.14"],
            ["1", "1", "2.00", "4.62", "3.42", "11.98", "19.95", "8.95", "2.87"],
            ["1.1", "2", "1.10", "3.72", "2.52", "8.50", "15.62", "4.62", "3.33"],
            ["1.1", "1.5", "1.60", "4.22", "3.02", "10.39", "17.95", "6.95", "3.09"],
            ["1.1", "1", "2.10", "4.72", "3.52", "12.38", "20.48", "9.48", "2.82"],
            ["1.2", "2", "1.20", "3.82", "2.62", "8.87", "16.07", "5.07", "3.28"],
            ["1.2", "1.5", "1.70", "4.32", "3.12", "10.78", "18.43", "7.43", "3.04"],
            ["1.2", "1", "2.20", "4.82", "3.62", "12.80", "21.02", "10.02", "2.76"],
        ])
        by_pair = {(row[0], row[1]): row for row in rows}
        # Zero-tape edge matches #261 (--felt-compression-sweep) on every output metric.
        felt_out = run("--felt-compression-sweep")
        self.assertEqual(felt_out.returncode, 0, felt_out.stderr)
        felt_rows = parse_sweep_table(felt_out.stdout)
        self.assertEqual(
            [[*row[3:7], row[8]] for row in rows[:3]],
            [row[2:] for row in felt_rows],
        )
        # Nominal-felt edge matches #228 foam ageing (--sweep single-point rows).
        foam_out = run("--sweep", "--shaft-offsets", "0", "--foam-tapes", "0,0.25,0.5,1",
                       "--print-tols", "0", "--torque-scales", "1")
        self.assertEqual(foam_out.returncode, 0, foam_out.stderr)
        foam_rows = parse_sweep_table(foam_out.stdout)
        for foam_row in foam_rows:
            stack_row = by_pair[(foam_row[1], "2")]
            self.assertEqual(stack_row[3:7], foam_row[4:8])
            self.assertEqual(stack_row[8], foam_row[9])
        # Nominal-felt edge matches #424 (--tape-tolerance-sweep) single-point columns.
        tape_out = run("--tape-tolerance-sweep")
        self.assertEqual(tape_out.returncode, 0, tape_out.stderr)
        for tape_row in parse_sweep_table(tape_out.stdout):
            stack_row = by_pair[(tape_row[0], "2")]
            self.assertEqual(stack_row[3:7], tape_row[2:6])
        # Equal net wall-normal shifts produce identical geometry and force outputs.
        self.assertEqual(by_pair[("0", "1")][2:], by_pair[("0.5", "1.5")][2:])
        self.assertEqual(by_pair[("0", "1")][2:], by_pair[("1", "2")][2:])
        self.assertEqual(by_pair[("0.5", "1")][2:], by_pair[("1", "1.5")][2:])

    def test_thickness_stack_sweep_custom_inputs_swing_and_unreachable(self):
        # #424 tolerance band x #261 felt endpoints.
        band = run("--thickness-stack-sweep", "--tape-thicknesses", "0.8,1.2",
                   "--felt-thicknesses", "2,1")
        self.assertEqual(band.returncode, 0, band.stderr)
        self.assertEqual(parse_sweep_table(band.stdout), [
            ["0.8", "2", "0.80", "3.42", "2.22", "7.40", "14.29", "3.29", "3.47"],
            ["0.8", "1", "1.80", "4.42", "3.22", "11.18", "18.93", "7.93", "2.98"],
            ["1.2", "2", "1.20", "3.82", "2.62", "8.87", "16.07", "5.07", "3.28"],
            ["1.2", "1", "2.20", "4.82", "3.62", "12.80", "21.02", "10.02", "2.76"],
        ])
        self.assertIn(
            "Rest clearance stacking: tape 0.40 mm + felt 1.00 mm = combined 1.40 mm",
            band.stdout,
        )
        self.assertIn(
            "Required swing stacking: tape 1.77 deg + felt 4.64 deg = linear sum 6.41 deg "
            "vs combined 6.72 deg (nonlinear stacking 0.31 deg).",
            band.stdout,
        )
        # Negative-zero normalization, thicker-than-nominal felt, deep swing and unreachable target.
        out = run("--thickness-stack-sweep", "--tape-thicknesses", "-0,10",
                  "--felt-thicknesses", "2.5,2,1.5", "--swing", "12")
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0][:3], ["0", "2.5", "-0.50"])
        self.assertLess(float(rows[0][7]), 0)
        self.assertEqual(rows[1], ["0", "2", "0.00", "2.62", "1.42", "4.60", "12.00", "0.00", "3.70"])
        self.assertEqual(rows[-1][5:], ["n/a", "n/a", "n/a", "n/a"])
        self.assertIn(
            "Required swing stacking: tape n/a deg + felt 4.05 deg = linear sum n/a deg "
            "vs combined n/a deg (nonlinear stacking n/a deg).",
            out.stdout,
        )
        # At --swing 45, zero-tape edge still matches --felt-compression-sweep --swing 45.
        deep = run("--thickness-stack-sweep", "--tape-thicknesses", "0", "--swing", "45")
        felt_deep = run("--felt-compression-sweep", "--swing", "45")
        self.assertEqual(deep.returncode, 0, deep.stderr)
        self.assertEqual(felt_deep.returncode, 0, felt_deep.stderr)
        self.assertEqual(
            [[*row[3:7], row[8]] for row in parse_sweep_table(deep.stdout)],
            [row[2:] for row in parse_sweep_table(felt_deep.stdout)],
        )

    def test_thickness_stack_sweep_can_report_negative_nonlinear_stacking(self):
        # Thick custom felt puts the required spoke angles above 90 degrees.
        out = run("--thickness-stack-sweep", "--tape-thicknesses", "0,1.2",
                  "--felt-thicknesses", "30,29")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Required swing depends nonlinearly on net shift", out.stdout)
        self.assertIn("vs combined 4.96 deg (nonlinear stacking -0.02 deg).", out.stdout)

    def test_thickness_stack_sweep_rejects_invalid_inputs(self):
        mode = "--thickness-stack-sweep"
        cases = [
            ("--felt-thicknesses", "2"),
            ("--felt-thicknesses", "2", "--sweep"),
            ("--felt-thicknesses", "2", "--felt-compression-sweep"),
            ("--felt-thicknesses", "2", "--tape-tolerance-sweep"),
            (mode, "--sweep"),
            (mode, "--felt-compression-sweep"),
            (mode, "--tape-tolerance-sweep"),
            (mode, "--dome-vertical-sweep"),
            (mode, "--seating-fraction-sweep"),
            (mode, "--horn-tolerance-sweep"),
            (mode, "--pad-tilt-sweep"),
            (mode, "--worst-corner"),
            (mode, "--monte-carlo"),
            (mode, "--foam-tapes", "1"),
            (mode, "--shaft-offsets", "0"),
            (mode, "--print-tols", "0"),
            (mode, "--torque-scales", "1"),
            (mode, "--rest-angle-offsets", "0"),
            (mode, "--dome-heights", "0"),
            (mode, "--delta", "1"),
            (mode, "--delta-deg", "1"),
            (mode, "--swing", "0"),
            (mode, "--swing", "4"),
            (mode, "--swing", "46"),
            (mode, "--tape-thicknesses", "0,1e308", "--felt-thicknesses", "0,1e308"),
        ]
        bad_values = ("", "1,", "-0.1", "-0.1,1", "nan", "inf", "-inf", "1e999", "1e-999", "abc")
        cases.extend((mode, "--tape-thicknesses", value) for value in bad_values)
        cases.extend((mode, "--felt-thicknesses", value) for value in bad_values)
        for argv in cases:
            with self.subTest(argv=argv):
                out = run(*argv)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_print_thickness_stack_sweep_validates_nominal_and_inputs(self):
        mod = load_module()
        nominal = mod.read_inputs()
        for bad_radius in (0.0, -1.0, float("nan"), float("inf")):
            with self.subTest(bad_radius=bad_radius):
                with self.assertRaises(ValueError):
                    mod.print_thickness_stack_sweep(
                        dict(nominal, pad_radius=bad_radius), 11.0, (0.0,), (2.0,),
                    )
        for bad_shaft_y in (float("nan"), float("inf")):
            with self.subTest(bad_shaft_y=bad_shaft_y):
                with self.assertRaises(ValueError):
                    mod.print_thickness_stack_sweep(
                        dict(nominal, shaft_y=bad_shaft_y), 11.0, (0.0,), (2.0,),
                    )
        for bad_pad_r in (-1.0, float("nan"), float("inf")):
            with self.subTest(bad_pad_r=bad_pad_r):
                with self.assertRaises(ValueError):
                    mod.print_thickness_stack_sweep(
                        dict(nominal, pad_r=bad_pad_r), 11.0, (0.0,), (2.0,),
                    )
        for bad_felt in (-1.0, float("nan"), float("inf")):
            with self.subTest(bad_felt=bad_felt):
                with self.assertRaises(ValueError):
                    mod.print_thickness_stack_sweep(
                        dict(nominal, felt=bad_felt), 11.0, (0.0,), (2.0,),
                    )
        with self.assertRaises(ValueError):
            mod.print_thickness_stack_sweep(nominal, 11.0, (), (2.0,))
        with self.assertRaises(ValueError):
            mod.print_thickness_stack_sweep(nominal, 11.0, (0.0,), ())
        with self.assertRaises(ValueError):
            mod.print_thickness_stack_sweep(nominal, 4.0, (0.0,), (2.0,))
        for bad_val in (-0.1, float("nan"), float("inf")):
            with self.subTest(bad_tape=bad_val):
                with self.assertRaises(ValueError):
                    mod.print_thickness_stack_sweep(nominal, 11.0, (bad_val,), (2.0,))
            with self.subTest(bad_felt_input=bad_val):
                with self.assertRaises(ValueError):
                    mod.print_thickness_stack_sweep(nominal, 11.0, (0.0,), (bad_val,))
        with self.assertRaises(ValueError):
            mod.print_thickness_stack_sweep(
                dict(nominal, shaft_y=1e308), 11.0, (1e308,), (2.0,),
            )
        with self.assertRaises(ValueError):
            mod.print_thickness_stack_sweep(
                dict(nominal, pad_r=1e308), 11.0, (0.0,), (1e308,),
            )

    def test_thickness_stack_options_preserve_felt_compression_abbreviations(self):
        expected = run("--felt-compression-sweep")
        self.assertEqual(expected.returncode, 0, expected.stderr)
        for option in ("--fe", "--fel", "--felt", "--felt-"):
            with self.subTest(option=option):
                out = run(option)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(out.stdout, expected.stdout)
                self.assertEqual(out.stderr, expected.stderr)

    def test_rest_trim_sweep_default_band_and_zero_trim_nominal_match(self):
        out = run("--rest-trim-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        self.assertIn("Servo rest-angle trim around the 90 deg rest angle", text)
        self.assertIn("analysis inputs framed as a deliberate servo rest-angle trim", text)
        self.assertIn("distinct from the #247 rest-angle seating error axis", text)
        self.assertIn("1.75 mm of press depth", text)
        self.assertIn("not a new criterion or threshold", text)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, text)
        self.assertIn("trim (deg)", text)
        self.assertIn("rest angle (deg)", text)
        for pad in ("upper", "lower"):
            for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)", "required swing (deg)"):
                self.assertIn(f"{pad} {metric}", text)
        rows = parse_sweep_table(text)
        self.assertEqual(rows, [
            ["-3", "87.00", "1.68", "0.48", "1.60", "8.00", "3.60", "2.40", "7.60", "14.00"],
            ["-2", "88.00", "1.98", "0.78", "2.60", "9.00", "3.27", "2.07", "6.60", "13.00"],
            ["-1", "89.00", "2.30", "1.10", "3.60", "10.00", "2.94", "1.74", "5.60", "12.00"],
            ["0", "90.00", "2.62", "1.42", "4.60", "11.00", "2.62", "1.42", "4.60", "11.00"],
            ["+1", "91.00", "2.94", "1.74", "5.60", "12.00", "2.30", "1.10", "3.60", "10.00"],
            ["+2", "92.00", "3.27", "2.07", "6.60", "13.00", "1.98", "0.78", "2.60", "9.00"],
            ["+3", "93.00", "3.60", "2.40", "7.60", "14.00", "1.68", "0.48", "1.60", "8.00"],
        ])
        # Opposite trim offsets swap upper and lower pad results.
        for neg_row, pos_row in zip(rows, reversed(rows)):
            self.assertEqual(neg_row[2:6], pos_row[6:10])
        # Zero-trim row matches the nominal --sweep figures for both pads.
        nominal_sweep = run("--sweep", "--shaft-offsets", "0", "--foam-tapes", "0",
                            "--print-tols", "0", "--torque-scales", "1")
        self.assertEqual(nominal_sweep.returncode, 0, nominal_sweep.stderr)
        nom_row = parse_sweep_table(nominal_sweep.stdout)[0]
        self.assertEqual(rows[3][2:6], nom_row[4:8])
        self.assertEqual(rows[3][6:10], nom_row[4:8])
        # Rest clearances and required swings agree with --seating-error-sweep at the same angles.
        seating = run("--seating-error-sweep")
        self.assertEqual(seating.returncode, 0, seating.stderr)
        seating_rows = parse_sweep_table(seating.stdout)
        for trim_row, seat_row in zip(rows, seating_rows):
            self.assertEqual(trim_row[0], seat_row[0])
            self.assertEqual([trim_row[2], trim_row[3], trim_row[5]], seat_row[1:4])
            self.assertEqual([trim_row[6], trim_row[7], trim_row[9]], seat_row[4:7])

    def test_rest_trim_sweep_custom_trims_and_swing(self):
        out = run("--rest-trim-sweep", "--rest-trims", "-5,-0,0.5,4,45")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["-5", "85.00", "1.08", "-0.12", "-0.40", "6.00", "4.29", "3.09", "9.60", "16.00"],
            ["0", "90.00", "2.62", "1.42", "4.60", "11.00", "2.62", "1.42", "4.60", "11.00"],
            ["+0.5", "90.50", "2.78", "1.58", "5.10", "11.50", "2.46", "1.26", "4.10", "10.50"],
            ["+4", "94.00", "3.94", "2.74", "8.60", "15.00", "1.38", "0.18", "0.60", "7.00"],
            ["+45", "135.00", "21.00", "19.80", "49.60", "56.00", "-5.00", "-6.20", "-40.40", "-34.00"],
        ])
        deep = run("--rest-trim-sweep", "--rest-trims=-2,0,+2", "--swing", "12")
        self.assertEqual(deep.returncode, 0, deep.stderr)
        self.assertIn("2.01 mm of press depth", deep.stdout)
        self.assertEqual(parse_sweep_table(deep.stdout), [
            ["-2", "88.00", "1.98", "0.78", "2.60", "10.00", "3.27", "2.07", "6.60", "14.00"],
            ["0", "90.00", "2.62", "1.42", "4.60", "12.00", "2.62", "1.42", "4.60", "12.00"],
            ["+2", "92.00", "3.27", "2.07", "6.60", "14.00", "1.98", "0.78", "2.60", "10.00"],
        ])
        edge = run("--rest-trim-sweep", "--rest-trims", "-45,0,45", "--swing", "45")
        self.assertEqual(edge.returncode, 0, edge.stderr)
        edge_rows = parse_sweep_table(edge.stdout)
        self.assertEqual(edge_rows[0], ["-45", "45.00", "-5.00", "-6.20", "-40.40", "0.00",
                                        "21.00", "19.80", "49.60", "90.00"])
        self.assertEqual(edge_rows[1], ["0", "90.00", "2.62", "1.42", "4.60", "45.00",
                                        "2.62", "1.42", "4.60", "45.00"])
        self.assertEqual(edge_rows[2], ["+45", "135.00", "21.00", "19.80", "49.60", "90.00",
                                        "-5.00", "-6.20", "-40.40", "0.00"])

    def test_rest_trim_sweep_rejects_invalid_inputs(self):
        mode = "--rest-trim-sweep"
        trims = "--rest-trims"
        cases = [
            (trims, "0"),
            (trims, "0", "--sweep"),
            (trims, "0", "--seating-error-sweep"),
            (trims, "0", "--monte-carlo"),
            (mode, "--sweep"),
            (mode, "--seating-error-sweep"),
            (mode, "--seating-fraction-sweep"),
            (mode, "--spline-offset-sweep"),
            (mode, "--pad-tilt-sweep"),
            (mode, "--tape-tolerance-sweep"),
            (mode, "--felt-compression-sweep"),
            (mode, "--thickness-stack-sweep"),
            (mode, "--horn-tolerance-sweep"),
            (mode, "--worst-corner"),
            (mode, "--monte-carlo"),
            (mode, "--foam-tapes", "1"),
            (mode, "--shaft-offsets", "0"),
            (mode, "--print-tols", "0"),
            (mode, "--torque-scales", "1"),
            (mode, "--rest-angle-offsets", "0"),
            (mode, "--delta", "1"),
            (mode, "--delta-deg", "1"),
            (mode, "--swing", "0"),
            (mode, "--swing", "4"),
            (mode, "--swing", "46"),
            (mode, "--swing", "nan"),
            (mode, "--swing", "inf"),
        ]
        bad_trims = (
            "", "0,", "nan", "inf", "-inf", "1e999", "1e-999", "abc",
            "-46", "46", "0,-45.1", "0,45.1", "1e308",
        )
        cases.extend((mode, trims, value) for value in bad_trims)
        for argv in cases:
            with self.subTest(argv=argv):
                out = run(*argv)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_print_rest_trim_sweep_validates_nominal_and_inputs(self):
        mod = load_module()
        nominal = mod.read_inputs()
        for bad_radius in (0.0, -1.0, float("nan"), float("inf")):
            with self.subTest(bad_radius=bad_radius):
                with self.assertRaises(ValueError):
                    mod.print_rest_trim_sweep(dict(nominal, pad_radius=bad_radius), 11.0, (0.0,))
        for bad_shaft_y in (float("nan"), float("inf")):
            with self.subTest(bad_shaft_y=bad_shaft_y):
                with self.assertRaises(ValueError):
                    mod.print_rest_trim_sweep(dict(nominal, shaft_y=bad_shaft_y), 11.0, (0.0,))
        for bad_spoke in (-1.0, 181.0, float("nan"), float("inf")):
            with self.subTest(bad_spoke=bad_spoke):
                with self.assertRaises(ValueError):
                    mod.print_rest_trim_sweep(dict(nominal, spoke_angle=bad_spoke), 11.0, (0.0,))
        for bad_pad_r in (-1.0, float("nan"), float("inf")):
            with self.subTest(bad_pad_r=bad_pad_r):
                with self.assertRaises(ValueError):
                    mod.print_rest_trim_sweep(dict(nominal, pad_r=bad_pad_r), 11.0, (0.0,))
        for bad_felt in (-1.0, float("nan"), float("inf")):
            with self.subTest(bad_felt=bad_felt):
                with self.assertRaises(ValueError):
                    mod.print_rest_trim_sweep(dict(nominal, felt=bad_felt), 11.0, (0.0,))
        for bad_swing in (0.0, -1.0, 4.0, 46.0, float("nan"), float("inf")):
            with self.subTest(bad_swing=bad_swing):
                with self.assertRaises(ValueError):
                    mod.print_rest_trim_sweep(nominal, bad_swing, (0.0,))
        with self.assertRaises(ValueError):
            mod.print_rest_trim_sweep(nominal, 11.0, ())
        for bad_trim in (float("nan"), float("inf"), float("-inf"), -46.0, 46.0):
            with self.subTest(bad_trim=bad_trim):
                with self.assertRaises(ValueError):
                    mod.print_rest_trim_sweep(nominal, 11.0, (bad_trim,))
        with self.assertRaises(ValueError):
            mod.print_rest_trim_sweep(dict(nominal, spoke_angle=90.0), 11.0, (91.0,))
        with self.assertRaises(ValueError):
            mod.print_rest_trim_sweep(dict(nominal, shaft_y=1e308), 11.0, (0.0,))

    def test_rest_trim_options_preserve_rest_angle_abbreviations(self):
        expected = run("--sweep", "--shaft-offsets", "0", "--foam-tapes", "0",
                       "--print-tols", "0", "--torque-scales", "1",
                       "--rest-angle-offsets", "-1,0,1")
        self.assertEqual(expected.returncode, 0, expected.stderr)
        for option in ("--re", "--res", "--rest", "--rest-"):
            for rest_args in ((option, "-1,0,1"), (f"{option}=-1,0,1",)):
                with self.subTest(rest_args=rest_args):
                    out = run("--sweep", "--shaft-offsets", "0", "--foam-tapes", "0",
                              "--print-tols", "0", "--torque-scales", "1", *rest_args)
                    self.assertEqual(out.returncode, 0, out.stderr)
                    self.assertEqual(out.stdout, expected.stdout)
                    self.assertEqual(out.stderr, expected.stderr)

    def test_trim_offset_sweep_default_grid_edges_and_compensation(self):
        out = run("--trim-offset-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        self.assertIn("Combined servo rest-angle trim and shaft offset sensitivity", text)
        self.assertIn("analysis inputs, not measurements", text)
        self.assertIn("CAD shaft_offset_y 5.2 mm", text)
        self.assertIn("1.75 mm of press depth", text)
        self.assertIn("not a new criterion or threshold", text)
        self.assertIn("no single rest-angle trim restores both pads simultaneously", text)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, text)

        grid_text, comp_text = text.split(
            "\nRest-angle trim needed to return required swing to 11.00 deg by shaft offset", 1,
        )
        grid_rows = parse_sweep_table(grid_text)
        self.assertEqual(grid_rows, [
            ["-1", "-3", "87.00", "2.68", "1.48", "5.13", "12.17", "4.60", "3.40", "11.13", "18.17"],
            ["-1", "-2", "88.00", "2.98", "1.78", "6.13", "13.17", "4.27", "3.07", "10.13", "17.17"],
            ["-1", "-1", "89.00", "3.30", "2.10", "7.13", "14.17", "3.94", "2.74", "9.13", "16.17"],
            ["-1", "0", "90.00", "3.62", "2.42", "8.13", "15.17", "3.62", "2.42", "8.13", "15.17"],
            ["-1", "+1", "91.00", "3.94", "2.74", "9.13", "16.17", "3.30", "2.10", "7.13", "14.17"],
            ["-1", "+2", "92.00", "4.27", "3.07", "10.13", "17.17", "2.98", "1.78", "6.13", "13.17"],
            ["-1", "+3", "93.00", "4.60", "3.40", "11.13", "18.17", "2.68", "1.48", "5.13", "12.17"],
            ["0", "-3", "87.00", "1.68", "0.48", "1.60", "8.00", "3.60", "2.40", "7.60", "14.00"],
            ["0", "-2", "88.00", "1.98", "0.78", "2.60", "9.00", "3.27", "2.07", "6.60", "13.00"],
            ["0", "-1", "89.00", "2.30", "1.10", "3.60", "10.00", "2.94", "1.74", "5.60", "12.00"],
            ["0", "0", "90.00", "2.62", "1.42", "4.60", "11.00", "2.62", "1.42", "4.60", "11.00"],
            ["0", "+1", "91.00", "2.94", "1.74", "5.60", "12.00", "2.30", "1.10", "3.60", "10.00"],
            ["0", "+2", "92.00", "3.27", "2.07", "6.60", "13.00", "1.98", "0.78", "2.60", "9.00"],
            ["0", "+3", "93.00", "3.60", "2.40", "7.60", "14.00", "1.68", "0.48", "1.60", "8.00"],
            ["+1", "-3", "87.00", "0.68", "-0.52", "-1.69", "4.24", "2.60", "1.40", "4.31", "10.24"],
            ["+1", "-2", "88.00", "0.98", "-0.22", "-0.69", "5.24", "2.27", "1.07", "3.31", "9.24"],
            ["+1", "-1", "89.00", "1.30", "0.10", "0.31", "6.24", "1.94", "0.74", "2.31", "8.24"],
            ["+1", "0", "90.00", "1.62", "0.42", "1.31", "7.24", "1.62", "0.42", "1.31", "7.24"],
            ["+1", "+1", "91.00", "1.94", "0.74", "2.31", "8.24", "1.30", "0.10", "0.31", "6.24"],
            ["+1", "+2", "92.00", "2.27", "1.07", "3.31", "9.24", "0.98", "-0.22", "-0.69", "5.24"],
            ["+1", "+3", "93.00", "2.60", "1.40", "4.31", "10.24", "0.68", "-0.52", "-1.69", "4.24"],
        ])
        # Opposite trims at the same shaft offset swap upper and lower pad results.
        for base in (0, 7, 14):
            block = grid_rows[base:base + 7]
            for neg_row, pos_row in zip(block, reversed(block)):
                self.assertEqual(neg_row[3:7], pos_row[7:11])
        # Zero-offset edge matches #448 --rest-trim-sweep identically.
        rest_trim = run("--rest-trim-sweep")
        self.assertEqual(rest_trim.returncode, 0, rest_trim.stderr)
        self.assertEqual(
            [row[1:] for row in grid_rows if row[0] == "0"],
            parse_sweep_table(rest_trim.stdout),
        )
        # Zero-trim edge matches #207 --sweep shaft-offset slice (zero foam and print, nominal torque).
        sweep_207 = run("--sweep", "--shaft-offsets", "-1,0,1", "--foam-tapes", "0",
                        "--print-tols", "0", "--torque-scales", "1")
        self.assertEqual(sweep_207.returncode, 0, sweep_207.stderr)
        zero_trim_rows = [row for row in grid_rows if row[1] == "0"]
        for combined_row, sweep_row in zip(zero_trim_rows, parse_sweep_table(sweep_207.stdout)):
            self.assertEqual(combined_row[0], sweep_row[0])
            self.assertEqual(combined_row[3:7], sweep_row[4:8])
            self.assertEqual(combined_row[7:11], sweep_row[4:8])

        comp_rows = parse_sweep_table(comp_text)
        self.assertEqual(comp_rows, [
            ["-1", "15.17", "-4.17", "85.83", "2.33", "1.13", "3.96", "11.00", "5.00", "3.80", "12.30", "19.34"],
            ["0", "11.00", "0.00", "90.00", "2.62", "1.42", "4.60", "11.00", "2.62", "1.42", "4.60", "11.00"],
            ["+1", "7.24", "3.76", "93.76", "2.86", "1.66", "5.07", "11.00", "0.45", "-0.75", "-2.45", "3.48"],
        ])
        # Zero-offset point requires zero trim and matches the nominal --sweep figures on both pads.
        nom_row = parse_sweep_table(sweep_207.stdout)[1]
        self.assertEqual(comp_rows[1][1:4], ["11.00", "0.00", "90.00"])
        self.assertEqual(comp_rows[1][4:8], nom_row[4:8])
        self.assertEqual(comp_rows[1][8:12], nom_row[4:8])

    def test_trim_offset_sweep_custom_inputs_swing_and_unreachable_cases(self):
        out = run("--trim-offset-sweep", "--shaft-offsets", "-5,-0,0.5,20,60",
                  "--rest-trims", "-4,-0,4")
        self.assertEqual(out.returncode, 0, out.stderr)
        grid_text, comp_text = out.stdout.split(
            "\nRest-angle trim needed to return required swing to 11.00 deg by shaft offset", 1,
        )
        grid_rows = parse_sweep_table(grid_text)
        self.assertEqual(len(grid_rows), 15)
        self.assertEqual([row[0] for row in grid_rows[::3]], ["-5", "0", "+0.5", "+20", "+60"])
        self.assertEqual([row[1] for row in grid_rows[:3]], ["-4", "0", "+4"])
        # -5 mm and +60 mm cannot reach the target press depth (n/a).
        self.assertEqual(grid_rows[1][6], "n/a")
        self.assertEqual(grid_rows[1][10], "n/a")
        self.assertEqual(grid_rows[-2][5:7], ["n/a", "n/a"])
        self.assertEqual(grid_rows[-2][9:11], ["n/a", "n/a"])

        comp_rows = parse_sweep_table(comp_text)
        self.assertEqual(len(comp_rows), 5)
        # Unreachable shaft offsets (-5 mm, +60 mm) report n/a across compensation metrics.
        self.assertEqual(comp_rows[0], ["-5", *(["n/a"] * 11)])
        self.assertEqual(comp_rows[4], ["+60", *(["n/a"] * 11)])
        # Zero offset reports zero trim and nominal figures.
        self.assertEqual(comp_rows[1], [
            "0", "11.00", "0.00", "90.00",
            "2.62", "1.42", "4.60", "11.00",
            "2.62", "1.42", "4.60", "11.00",
        ])
        # +0.5 mm needs positive trim and brings upper back to 11.00 deg.
        self.assertEqual(comp_rows[2][0:4], ["+0.5", "9.08", "1.92", "91.92"])
        self.assertEqual(comp_rows[2][7], "11.00")
        self.assertEqual(comp_rows[2][11], "7.15")
        # +20 mm has reachable untrimmed swing (-41.57 deg) but required trim (+52.57 deg)
        # places the lower spoke outside the 0-180 deg cosine branch -> n/a.
        self.assertEqual(comp_rows[3], ["+20", "-41.57", *(["n/a"] * 10)])

        # Custom --swing 12 matches --rest-trim-sweep --swing 12 on the zero-offset edge.
        deep = run("--trim-offset-sweep", "--shaft-offsets=-1,0,+1", "--rest-trims=-2,0,+2", "--swing", "12")
        self.assertEqual(deep.returncode, 0, deep.stderr)
        self.assertIn("2.01 mm of press depth", deep.stdout)
        deep_grid, deep_comp = deep.stdout.split(
            "\nRest-angle trim needed to return required swing to 12.00 deg by shaft offset", 1,
        )
        rest_deep = run("--rest-trim-sweep", "--rest-trims=-2,0,+2", "--swing", "12")
        self.assertEqual(rest_deep.returncode, 0, rest_deep.stderr)
        self.assertEqual(
            [row[1:] for row in parse_sweep_table(deep_grid) if row[0] == "0"],
            parse_sweep_table(rest_deep.stdout),
        )
        deep_comp_rows = parse_sweep_table(deep_comp)
        self.assertEqual(deep_comp_rows[1], [
            "0", "12.00", "0.00", "90.00",
            "2.62", "1.42", "4.60", "12.00",
            "2.62", "1.42", "4.60", "12.00",
        ])
        self.assertEqual(deep_comp_rows[0][7], "12.00")
        self.assertEqual(deep_comp_rows[2][7], "12.00")

        # Boundary --swing 45: -1 mm cannot reach target (n/a), 0 mm needs 0.00 trim, +1 mm trims back to 45.00.
        edge = run("--trim-offset-sweep", "--shaft-offsets=-1,0,1", "--rest-trims", "0", "--swing", "45")
        self.assertEqual(edge.returncode, 0, edge.stderr)
        _, edge_comp = edge.stdout.split(
            "\nRest-angle trim needed to return required swing to 45.00 deg by shaft offset", 1,
        )
        edge_comp_rows = parse_sweep_table(edge_comp)
        self.assertEqual(edge_comp_rows[0], ["-1", *(["n/a"] * 11)])
        self.assertEqual(edge_comp_rows[1][1:4], ["45.00", "0.00", "90.00"])
        self.assertEqual(edge_comp_rows[1][7], "45.00")
        self.assertEqual(edge_comp_rows[1][11], "45.00")
        self.assertEqual(edge_comp_rows[2][7], "45.00")

    def test_trim_offset_sweep_rejects_invalid_inputs(self):
        mode = "--trim-offset-sweep"
        cases = [
            ("--rest-trims", "0", "--sweep"),
            ("--rest-trims", "0", "--spline-offset-sweep"),
            ("--shaft-offsets", "0", "--rest-trim-sweep"),
            (mode, "--sweep"),
            (mode, "--seating-error-sweep"),
            (mode, "--rest-trim-sweep"),
            (mode, "--seating-fraction-sweep"),
            (mode, "--spline-offset-sweep"),
            (mode, "--spline-teeth-sweep"),
            (mode, "--pad-tilt-sweep"),
            (mode, "--tape-tolerance-sweep"),
            (mode, "--felt-compression-sweep"),
            (mode, "--thickness-stack-sweep"),
            (mode, "--dome-vertical-sweep"),
            (mode, "--horn-tolerance-sweep"),
            (mode, "--worst-corner"),
            (mode, "--monte-carlo"),
            (mode, "--foam-tapes", "1"),
            (mode, "--print-tols", "0"),
            (mode, "--torque-scales", "1"),
            (mode, "--rest-angle-offsets", "0"),
            (mode, "--dome-heights", "0"),
            (mode, "--delta", "1"),
            (mode, "--delta-deg", "1"),
            (mode, "--swing", "0"),
            (mode, "--swing", "4"),
            (mode, "--swing", "46"),
            (mode, "--swing", "nan"),
            (mode, "--swing", "inf"),
        ]
        bad_offsets = ("", "0,", "nan", "inf", "-inf", "1e999", "1e-999", "abc")
        bad_trims = (
            "", "0,", "nan", "inf", "-inf", "1e999", "1e-999", "abc",
            "-46", "46", "0,-45.1", "0,45.1", "1e308",
        )
        cases.extend((mode, "--shaft-offsets", value) for value in bad_offsets)
        cases.extend((mode, "--rest-trims", value) for value in bad_trims)
        for argv in cases:
            with self.subTest(argv=argv):
                out = run(*argv)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_print_trim_offset_sweep_validates_nominal_and_inputs(self):
        mod = load_module()
        nominal = mod.read_inputs(sweep=True)
        for bad_radius in (0.0, -1.0, float("nan"), float("inf")):
            with self.subTest(bad_radius=bad_radius):
                with self.assertRaises(ValueError):
                    mod.print_trim_offset_sweep(dict(nominal, pad_radius=bad_radius), 11.0, (0.0,), (0.0,))
        for bad_shaft_y in (float("nan"), float("inf")):
            with self.subTest(bad_shaft_y=bad_shaft_y):
                with self.assertRaises(ValueError):
                    mod.print_trim_offset_sweep(dict(nominal, shaft_y=bad_shaft_y), 11.0, (0.0,), (0.0,))
        for bad_shaft_off_y in (float("nan"), float("inf")):
            with self.subTest(bad_shaft_off_y=bad_shaft_off_y):
                with self.assertRaises(ValueError):
                    mod.print_trim_offset_sweep(dict(nominal, shaft_offset_y=bad_shaft_off_y), 11.0, (0.0,), (0.0,))
        for bad_spoke in (-1.0, 181.0, float("nan"), float("inf")):
            with self.subTest(bad_spoke=bad_spoke):
                with self.assertRaises(ValueError):
                    mod.print_trim_offset_sweep(dict(nominal, spoke_angle=bad_spoke), 11.0, (0.0,), (0.0,))
        for bad_pad_r in (-1.0, float("nan"), float("inf")):
            with self.subTest(bad_pad_r=bad_pad_r):
                with self.assertRaises(ValueError):
                    mod.print_trim_offset_sweep(dict(nominal, pad_r=bad_pad_r), 11.0, (0.0,), (0.0,))
        for bad_felt in (-1.0, float("nan"), float("inf")):
            with self.subTest(bad_felt=bad_felt):
                with self.assertRaises(ValueError):
                    mod.print_trim_offset_sweep(dict(nominal, felt=bad_felt), 11.0, (0.0,), (0.0,))
        for bad_swing in (0.0, -1.0, 4.0, 46.0, float("nan"), float("inf")):
            with self.subTest(bad_swing=bad_swing):
                with self.assertRaises(ValueError):
                    mod.print_trim_offset_sweep(nominal, bad_swing, (0.0,), (0.0,))
        with self.assertRaises(ValueError):
            mod.print_trim_offset_sweep(nominal, 11.0, (), (0.0,))
        with self.assertRaises(ValueError):
            mod.print_trim_offset_sweep(nominal, 11.0, (0.0,), ())
        for bad_off in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(bad_off=bad_off):
                with self.assertRaises(ValueError):
                    mod.print_trim_offset_sweep(nominal, 11.0, (bad_off,), (0.0,))
        for bad_trim in (float("nan"), float("inf"), float("-inf"), -46.0, 46.0):
            with self.subTest(bad_trim=bad_trim):
                with self.assertRaises(ValueError):
                    mod.print_trim_offset_sweep(nominal, 11.0, (0.0,), (bad_trim,))
        with self.assertRaises(ValueError):
            mod.print_trim_offset_sweep(dict(nominal, spoke_angle=90.0), 11.0, (0.0,), (91.0,))
        with self.assertRaises(ValueError):
            mod.print_trim_offset_sweep(dict(nominal, shaft_y=1e308), 11.0, (-1e308,), (0.0,))
        with self.assertRaises(ValueError):
            mod.print_trim_offset_sweep(dict(nominal, shaft_y=1e308), 11.0, (0.0,), (0.0,))

    def test_spline_teeth_sweep_default_counts_and_25_tooth_match(self):
        out = run("--spline-teeth-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        self.assertIn("Horn spline tooth count sensitivity", text)
        self.assertIn("stated analysis inputs around the #266 25-tooth", text)
        self.assertIn("360 / 25 = 14.4 deg", text)
        self.assertIn("1.75 mm of press depth", text)
        self.assertIn("not a new criterion or threshold", text)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, text)
        for header in ("teeth", "step (deg)", "seating offset (teeth)"):
            self.assertIn(header, text)
        for pad in ("upper", "lower"):
            for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)", "required swing (deg)"):
                self.assertIn(f"{pad} {metric}", text)
        rows = parse_sweep_table(text)
        self.assertEqual(rows, [
            ["20", "18.00", "-1", "-2.17", "-3.37", "-13.40", "-7.00", "9.20", "8.00", "22.60", "29.00"],
            ["20", "18.00", "+1", "9.20", "8.00", "22.60", "29.00", "-2.17", "-3.37", "-13.40", "-7.00"],
            ["25", "14.40", "-1", "-1.38", "-2.58", "-9.80", "-3.40", "7.76", "6.56", "19.00", "25.40"],
            ["25", "14.40", "+1", "7.76", "6.56", "19.00", "25.40", "-1.38", "-2.58", "-9.80", "-3.40"],
            ["30", "12.00", "-1", "-0.81", "-2.01", "-7.40", "-1.00", "6.84", "5.64", "16.60", "23.00"],
            ["30", "12.00", "+1", "6.84", "5.64", "16.60", "23.00", "-0.81", "-2.01", "-7.40", "-1.00"],
        ])
        # For each tooth count, -1 and +1 tooth offsets swap upper and lower pad results.
        for i in range(0, len(rows), 2):
            self.assertEqual(rows[i][0:2], rows[i + 1][0:2])
            self.assertEqual(rows[i][3:7], rows[i + 1][7:11])
            self.assertEqual(rows[i][7:11], rows[i + 1][3:7])
        # The 25-tooth rows match the existing #266 --spline-offset-sweep results at zero shaft offset.
        spline_266 = run("--spline-offset-sweep")
        self.assertEqual(spline_266.returncode, 0, spline_266.stderr)
        zero_shaft_266 = [row for row in parse_sweep_table(spline_266.stdout) if row[0] == "0"]
        self.assertEqual(len(zero_shaft_266), 2)
        rows_25 = [row for row in rows if row[0] == "25"]
        self.assertEqual(len(rows_25), 2)
        for row_456, row_266 in zip(rows_25, zero_shaft_266):
            self.assertEqual(row_456[2], row_266[1])
            self.assertEqual([row_456[3], row_456[4], row_456[6]], row_266[2:5])
            self.assertEqual([row_456[7], row_456[8], row_456[10]], row_266[5:8])

    def test_spline_teeth_sweep_custom_counts_swing_and_trim_cross_check(self):
        out = run("--spline-teeth-sweep", "--spline-teeth", "8,21,24")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["8", "45.00", "-1", "-5.00", "-6.20", "-40.40", "-34.00", "21.00", "19.80", "49.60", "56.00"],
            ["8", "45.00", "+1", "21.00", "19.80", "49.60", "56.00", "-5.00", "-6.20", "-40.40", "-34.00"],
            ["21", "17.14", "-1", "-1.99", "-3.19", "-12.54", "-6.14", "8.85", "7.65", "21.74", "28.14"],
            ["21", "17.14", "+1", "8.85", "7.65", "21.74", "28.14", "-1.99", "-3.19", "-12.54", "-6.14"],
            ["24", "15.00", "-1", "-1.52", "-2.72", "-10.40", "-4.00", "8.00", "6.80", "19.60", "26.00"],
            ["24", "15.00", "+1", "8.00", "6.80", "19.60", "26.00", "-1.52", "-2.72", "-10.40", "-4.00"],
        ])
        # 360, 180 and 120 teeth give 1, 2 and 3 deg steps matching --rest-trim-sweep at +/-1, +/-2, +/-3 deg.
        fine = run("--spline-teeth-sweep", "--spline-teeth=360,180,120")
        self.assertEqual(fine.returncode, 0, fine.stderr)
        fine_rows = parse_sweep_table(fine.stdout)
        trim_out = run("--rest-trim-sweep")
        self.assertEqual(trim_out.returncode, 0, trim_out.stderr)
        trim_by_angle = {row[0]: row[2:] for row in parse_sweep_table(trim_out.stdout)}
        for idx, step_int in enumerate((1, 2, 3)):
            neg_row, pos_row = fine_rows[2 * idx], fine_rows[2 * idx + 1]
            self.assertEqual(neg_row[1], f"{step_int:.2f}")
            self.assertEqual(neg_row[3:], trim_by_angle[f"-{step_int}"])
            self.assertEqual(pos_row[3:], trim_by_angle[f"+{step_int}"])
        deep = run("--spline-teeth-sweep", "--spline-teeth", "25", "--swing", "12")
        self.assertEqual(deep.returncode, 0, deep.stderr)
        self.assertIn("2.01 mm of press depth", deep.stdout)
        self.assertEqual(parse_sweep_table(deep.stdout), [
            ["25", "14.40", "-1", "-1.38", "-2.58", "-9.80", "-2.40", "7.76", "6.56", "19.00", "26.40"],
            ["25", "14.40", "+1", "7.76", "6.56", "19.00", "26.40", "-1.38", "-2.58", "-9.80", "-2.40"],
        ])
        edge = run("--spline-teeth-sweep", "--spline-teeth", "8,25", "--swing", "45")
        self.assertEqual(edge.returncode, 0, edge.stderr)
        self.assertEqual(parse_sweep_table(edge.stdout), [
            ["8", "45.00", "-1", "-5.00", "-6.20", "-40.40", "0.00", "21.00", "19.80", "49.60", "90.00"],
            ["8", "45.00", "+1", "21.00", "19.80", "49.60", "90.00", "-5.00", "-6.20", "-40.40", "0.00"],
            ["25", "14.40", "-1", "-1.38", "-2.58", "-9.80", "30.60", "7.76", "6.56", "19.00", "59.40"],
            ["25", "14.40", "+1", "7.76", "6.56", "19.00", "59.40", "-1.38", "-2.58", "-9.80", "30.60"],
        ])

    def test_spline_teeth_sweep_rejects_invalid_inputs(self):
        mode = "--spline-teeth-sweep"
        teeth_opt = "--spline-teeth"
        cases = [
            (teeth_opt, "25"),
            (teeth_opt, "25", "--sweep"),
            (teeth_opt, "25", "--spline-offset-sweep"),
            (teeth_opt, "25", "--monte-carlo"),
            (mode, "--sweep"),
            (mode, "--seating-error-sweep"),
            (mode, "--rest-trim-sweep"),
            (mode, "--seating-fraction-sweep"),
            (mode, "--spline-offset-sweep"),
            (mode, "--pad-tilt-sweep"),
            (mode, "--tape-tolerance-sweep"),
            (mode, "--felt-compression-sweep"),
            (mode, "--thickness-stack-sweep"),
            (mode, "--horn-tolerance-sweep"),
            (mode, "--worst-corner"),
            (mode, "--monte-carlo"),
            (mode, "--foam-tapes", "1"),
            (mode, "--shaft-offsets", "0"),
            (mode, "--print-tols", "0"),
            (mode, "--torque-scales", "1"),
            (mode, "--rest-angle-offsets", "0"),
            (mode, "--delta", "1"),
            (mode, "--delta-deg", "1"),
            (mode, "--swing", "0"),
            (mode, "--swing", "4"),
            (mode, "--swing", "46"),
            (mode, "--swing", "nan"),
            (mode, "--swing", "inf"),
        ]
        bad_teeth = (
            "", "25,", ",25", "0", "-25", "25,-20", "25.5", "25.0", "1e2", "1_000",
            "nan", "inf", "-inf", "abc", "1", "7", "20,7", "1" + "0" * 400, "1" + "0" * 5000,
        )
        cases.extend((mode, teeth_opt, value) for value in bad_teeth)
        for argv in cases:
            with self.subTest(argv=argv):
                out = run(*argv)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_print_spline_teeth_sweep_validates_nominal_and_inputs(self):
        mod = load_module()
        nominal = mod.read_inputs()
        for bad_radius in (0.0, -1.0, float("nan"), float("inf")):
            with self.subTest(bad_radius=bad_radius):
                with self.assertRaises(ValueError):
                    mod.print_spline_teeth_sweep(dict(nominal, pad_radius=bad_radius), 11.0, (25,))
        for bad_shaft_y in (float("nan"), float("inf")):
            with self.subTest(bad_shaft_y=bad_shaft_y):
                with self.assertRaises(ValueError):
                    mod.print_spline_teeth_sweep(dict(nominal, shaft_y=bad_shaft_y), 11.0, (25,))
        for bad_spoke in (-1.0, 181.0, float("nan"), float("inf")):
            with self.subTest(bad_spoke=bad_spoke):
                with self.assertRaises(ValueError):
                    mod.print_spline_teeth_sweep(dict(nominal, spoke_angle=bad_spoke), 11.0, (25,))
        for bad_pad_r in (-1.0, float("nan"), float("inf")):
            with self.subTest(bad_pad_r=bad_pad_r):
                with self.assertRaises(ValueError):
                    mod.print_spline_teeth_sweep(dict(nominal, pad_r=bad_pad_r), 11.0, (25,))
        for bad_felt in (-1.0, float("nan"), float("inf")):
            with self.subTest(bad_felt=bad_felt):
                with self.assertRaises(ValueError):
                    mod.print_spline_teeth_sweep(dict(nominal, felt=bad_felt), 11.0, (25,))
        for bad_swing in (0.0, -1.0, 4.0, 46.0, float("nan"), float("inf")):
            with self.subTest(bad_swing=bad_swing):
                with self.assertRaises(ValueError):
                    mod.print_spline_teeth_sweep(nominal, bad_swing, (25,))
        with self.assertRaises(ValueError):
            mod.print_spline_teeth_sweep(nominal, 11.0, ())
        for bad_teeth in (0, -25, True, False, 25.5, "25", 7, 10 ** 325, 10 ** 400):
            with self.subTest(bad_teeth=bad_teeth):
                with self.assertRaises(ValueError):
                    mod.print_spline_teeth_sweep(nominal, 11.0, (bad_teeth,))
        with self.assertRaises(ValueError):
            mod.print_spline_teeth_sweep(dict(nominal, shaft_y=1e308), 11.0, (25,))

    def test_spline_teeth_options_preserve_spline_offset_abbreviations(self):
        expected = run("--spline-offset-sweep")
        self.assertEqual(expected.returncode, 0, expected.stderr)
        for option in ("--sp", "--spl", "--spli", "--splin", "--spline", "--spline-"):
            with self.subTest(option=option):
                out = run(option)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(out.stdout, expected.stdout)
                self.assertEqual(out.stderr, expected.stderr)

    def test_unit_sweep_retains_torque_scale_option_abbreviations(self):
        expected = run("--sweep", "--torque-scales", "1")
        self.assertEqual(expected.returncode, 0, expected.stderr)
        for args in (("--t", "1"), ("--torque-s=1",), ("--torque-scale", "1")):
            with self.subTest(args=args):
                out = run("--sweep", *args)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(out.stdout, expected.stdout)
                self.assertEqual(out.stderr, expected.stderr)

    def test_torque_scale_sweep_default_range_and_discrepancy_preserved(self):
        out = run("--torque-scale-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        self.assertIn("spoke_angle 45 deg, pad_radius 26 mm, swing 11 deg (spoke angle phi = 34 deg)", text)
        self.assertIn("not the contact normal force", text)
        self.assertIn("At nominal torque (scale 1), docs/LIGHT_SWITCH.md quotes", text)
        self.assertIn("would need phi = 54 deg, above the rest angle 45", text)
        self.assertIn("along-face projection at phi = 36 deg (swing 9 deg)", text)
        self.assertIn("unreconciled, not confirmed or replaced here", text)
        self.assertIn("2-4 N rocker force estimate remains unverified", text)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, text)
        rows = parse_sweep_table(text)
        self.assertEqual(rows, [
            ["0.7", "1.26", "4.75", "2.66"],
            ["0.85", "1.53", "5.77", "3.23"],
            ["1", "1.80", "6.79", "3.80"],
            ["1.15", "2.07", "7.81", "4.37"],
        ])
        sweep = run("--sweep", "--shaft-offsets", "0", "--foam-tapes", "0",
                    "--print-tols", "0", "--torque-scales", "0.7,0.85,1,1.15")
        self.assertEqual(sweep.returncode, 0, sweep.stderr)
        sweep_rows = parse_sweep_table(sweep.stdout)
        self.assertEqual([row[3] for row in rows], [row[9] for row in sweep_rows])

    def test_torque_scale_sweep_custom_scales_and_swing(self):
        out = run("--torque-scale-sweep", "--torque-scales", "1.2,1,0.5", "--swing", "15")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("swing 15 deg (spoke angle phi = 30 deg)", out.stdout)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["1.2", "2.16", "8.15", "4.07"],
            ["1", "1.80", "6.79", "3.39"],
            ["0.5", "0.90", "3.39", "1.70"],
        ])
        zero_wall = run("--torque-scale-sweep", "--swing", "45")
        self.assertEqual(zero_wall.returncode, 0, zero_wall.stderr)
        self.assertEqual(parse_sweep_table(zero_wall.stdout), [
            ["0.7", "1.26", "4.75", "0.00"],
            ["0.85", "1.53", "5.77", "0.00"],
            ["1", "1.80", "6.79", "0.00"],
            ["1.15", "2.07", "7.81", "0.00"],
        ])

    def test_torque_scale_sweep_invalid_options(self):
        mode = "--torque-scale-sweep"
        scales = "--torque-scales"
        cases = [
            (mode, "--sweep"),
            (mode, "--seating-error-sweep"),
            (mode, "--pad-tilt-sweep"),
            (mode, "--inverse-tuning"),
            (mode, "--felt-compression-sweep"),
            (mode, "--spline-offset-sweep"),
            (mode, "--plate-protrusion-sweep"),
            (mode, "--arm-radius-sweep"),
            (mode, "--rocker-stiffness-sweep"),
            (mode, "--shaft-offsets", "0"),
            (mode, "--foam-tapes", "0"),
            (mode, "--print-tols", "0"),
            (mode, "--rest-angle-offsets", "0"),
            (mode, "--plate-offsets", "0"),
            (mode, "--rocker-stiffness-scales", "1"),
            (mode, "--delta", "1"),
            (mode, "--delta-deg", "1"),
            (mode, "--swing", "50"),
        ]
        cases.extend((mode, scales, value) for value in ("", "1,", "0", "-1,1", "nan", "inf", "1e-999", "1e308"))
        for argv in cases:
            with self.subTest(argv=argv):
                out = run(*argv)
                self.assertEqual(out.returncode, 2)
                self.assertIn("INVALID", out.stderr)
                self.assertEqual(out.stdout, "")

    def test_sweep_unreachable_geometry(self):
        out = run(
            "--sweep",
            "--shaft-offsets", "0,60",
            "--foam-tapes", "10",
            "--print-tols", "0",
            "--torque-scales", "1",
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        too_far, too_close = parse_sweep_table(out.stdout)
        self.assertGreater(float(too_far[5]), 0)
        self.assertLess(float(too_close[5]), 0)
        for row in (too_far, too_close):
            self.assertEqual(row[6:], ["n/a", "n/a", "no", "n/a"])
        self.assertIn("n/a means no angle places the pad at that face or target", out.stdout)

    def test_pad_tilt_sweep_combines_adhesive_tilt_and_seating(self):
        out = run("--pad-tilt-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("default 81-row grid", out.stdout)
        self.assertIn("80 mm CAD pad height", out.stdout)
        baseline = [float(row[7]) for row in parse_sweep_table(run("--sweep").stdout)]
        rows = parse_sweep_table(out.stdout)
        self.assertEqual([row[0] for row in rows], ["0", "0.25", "0.5", "0.75", "1"])
        self.assertEqual(rows[0][1:], ["0.00", f"{min(baseline):.2f} to {max(baseline):.2f}",
                                       "11.00 to 11.00"])
        self.assertEqual(rows[-1][1:], ["0.70", "3.12 to 27.18", "8.34 to 13.86"])

    def test_pad_tilt_sweep_counts_unreachable_edges_at_deeper_target(self):
        out = run("--pad-tilt-sweep", "--swing", "45")
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual(rows[0][-1], "45.00 to 45.00")
        self.assertEqual(rows[-1][-1], "31.69 to 31.69 (81/162 unreachable)")

    def test_felt_compression_at_nominal_geometry(self):
        out = run("--felt-compression-sweep")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("analysis inputs", out.stdout)
        self.assertIn("1.75 mm", out.stdout)
        self.assertIn("at the required swing", out.stdout)
        self.assertEqual(parse_sweep_table(out.stdout), [
            ["2.00", "7.00", "2.62", "1.42", "4.60", "11.00", "3.80"],
            ["1.50", "6.50", "3.12", "1.92", "6.33", "13.02", "3.60"],
            ["1.00", "6.00", "3.62", "2.42", "8.13", "15.17", "3.38"],
        ])

    def test_felt_compression_with_unreachable_target(self):
        out = run("--felt-compression-sweep", "--swing", "45")
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = parse_sweep_table(out.stdout)
        self.assertEqual([row[4:] for row in rows], [
            ["4.60", "45.00", "0.00"], ["6.33", "n/a", "n/a"], ["8.13", "n/a", "n/a"],
        ])

    def test_inverse_tuning_reports_each_study_case(self):
        out = run("--inverse-tuning")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("LIGHT_PRESS_DELTA_DEG", out.stdout)
        self.assertIn("1.75 mm", out.stdout)
        by_case = {}
        for case, *row in parse_sweep_table(out.stdout):
            by_case.setdefault(case, []).append(row)

        baseline = parse_sweep_table(run("--sweep").stdout)
        expected = []
        for row in baseline:
            touch, full_press = map(float, row[6:8])
            deltas = [str(delta) for delta in range(11, 16) if delta >= max(touch, full_press)]
            expected.append([*row[:4], ", ".join(deltas) or "none"])
        self.assertEqual(len(expected), 81)
        self.assertEqual(by_case.pop("Variation grid"), expected)
        self.assertEqual(by_case.pop("Nominal"), [["0", "0", "0", "1", "11, 12, 13, 14, 15"]])
        self.assertEqual(by_case.pop("Full seating cancellation"), [
            [shaft, foam, print_tol, "1", "11, 12, 13, 14, 15"]
            for shaft in ("-1", "+1") for foam in ("0", "1") for print_tol in ("-0.5", "+0.5")
        ])
        self.assertEqual(by_case.pop("Foam ageing"), [
            ["0", "1", "0", "1", "none"],
            ["0", "0.5", "0", "1", "14, 15"],
            ["0", "0.25", "0", "1", "12, 13, 14, 15"],
        ])
        self.assertEqual(by_case, {})

    def test_sweep_invalid_options(self):
        cases = (
            ("--flex-deflections", "0"),
            ("--arm-flex-sweep", "--sweep"),
            ("--arm-flex-sweep", "--worst-corner"),
            ("--arm-flex-sweep", "--rocker-stiffness-scales", "1"),
            ("--arm-flex-sweep", "--delta", "1"),
            ("--arm-flex-sweep", "--flex-deflections", "-1,0"),
            ("--arm-flex-sweep", "--flex-deflections", "nan"),
            ("--arm-flex-sweep", "--flex-deflections", "0,"),
            ("--arm-flex-sweep", "--swing", "4"),
            ("--arm-flex-sweep", "--swing", "46"),
            ("--axis-ranking",),
            ("--axis-ranking", "--sweep"),
            ("--worst-corner", "--sweep"),
            ("--worst-corner", "--felt-compression-sweep"),
            ("--worst-corner", "--shaft-offsets", "0"),
            ("--worst-corner", "--foam-tapes", "0"),
            ("--worst-corner", "--plate-offsets", "0"),
            ("--worst-corner", "--rest-angle-offsets", "0"),
            ("--worst-corner", "--swing", "12"),
            ("--shaft-offsets", "0"),                  # missing --sweep
            ("--foam-tapes", "0"),                     # missing --sweep
            ("--print-tols", "0"),                     # missing --sweep
            ("--torque-scales", "1"),                  # missing --sweep
            ("--rest-angle-offsets", "0"),             # missing --sweep
            ("--seating-error-sweep", "--sweep"),       # conflicting modes
            ("--seating-error-sweep", "--delta", "1"),  # single-input option
            ("--seating-error-sweep", "--foam-tapes", "1"),  # nominal geometry only
            ("--seating-error-sweep", "--swing", "50"), # exceeds nominal spoke_angle 45
            ("--pad-tilt-sweep", "--sweep"),
            ("--pad-tilt-sweep", "--seating-error-sweep"),
            ("--pad-tilt-sweep", "--delta-deg", "1"),
            ("--pad-tilt-sweep", "--shaft-offsets", "0"),
            ("--pad-tilt-sweep", "--swing", "50"),
            ("--felt-compression-sweep", "--sweep"),
            ("--felt-compression-sweep", "--seating-error-sweep"),
            ("--felt-compression-sweep", "--pad-tilt-sweep"),
            ("--felt-compression-sweep", "--inverse-tuning"),
            ("--felt-compression-sweep", "--delta", "1"),
            ("--felt-compression-sweep", "--foam-tapes", "1"),
            ("--felt-compression-sweep", "--swing", "50"),
            ("--spline-offset-sweep", "--sweep"),
            ("--spline-offset-sweep", "--seating-error-sweep"),
            ("--spline-offset-sweep", "--delta", "1"),
            ("--spline-offset-sweep", "--rest-angle-offsets", "0"),
            ("--spline-offset-sweep", "--shaft-offsets", "nan"),
            ("--spline-offset-sweep", "--swing", "50"),
            ("--plate-offsets", "0"),
            ("--plate-protrusion-sweep", "--sweep"),
            ("--plate-protrusion-sweep", "--spline-offset-sweep"),
            ("--plate-protrusion-sweep", "--shaft-offsets", "0"),
            ("--plate-protrusion-sweep", "--foam-tapes", "1"),
            ("--plate-protrusion-sweep", "--delta", "1"),
            ("--plate-protrusion-sweep", "--plate-offsets", "nan"),
            ("--plate-protrusion-sweep", "--plate-offsets", "0,"),
            ("--plate-protrusion-sweep", "--swing", "50"),
            ("--arm-radius-sweep", "--sweep"),
            ("--arm-radius-sweep", "--plate-protrusion-sweep"),
            ("--arm-radius-sweep", "--shaft-offsets", "0"),
            ("--arm-radius-sweep", "--delta", "1"),
            ("--arm-radius-sweep", "--swing", "50"),
            ("--inverse-tuning", "--sweep"),
            ("--inverse-tuning", "--seating-error-sweep"),
            ("--inverse-tuning", "--pad-tilt-sweep"),
            ("--inverse-tuning", "--delta", "1"),
            ("--inverse-tuning", "--shaft-offsets", "0"),
            ("--inverse-tuning", "--swing", "12"),
            ("--sweep", "--delta", "1"),               # single-input option in sweep mode
            ("--sweep", "--delta-deg", "1"),           # single-input option in sweep mode
            ("--sweep", "--swing", "50"),              # exceeds nominal spoke_angle 45
            ("--sweep", "--foam-tapes", "-0.5"),       # negative foam thickness
            ("--monte-carlo", "--worst-corner"),
            ("--monte-carlo", "--foam-tapes", "0"),
            ("--monte-carlo", "--swing", "12"),
            ("--sweep", "--foam-tapes", "0,-1"),       # negative foam item
            ("--sweep", "--torque-scales", "0"),       # zero torque scale
            ("--sweep", "--torque-scales", "-1"),      # negative torque scale
            ("--sweep", "--shaft-offsets", ""),        # empty list
            ("--sweep", "--shaft-offsets", "0,"),      # trailing comma
            ("--sweep", "--print-tols", "nan"),        # non-finite
            ("--sweep", "--torque-scales", "inf"),     # non-finite
            ("--sweep", "--rest-angle-offsets", ""),   # empty list
            ("--sweep", "--rest-angle-offsets", "nan"),  # non-finite
            ("--sweep", "--rest-angle-offsets", "0,"),  # trailing comma
            ("--sweep", "--shaft-offsets", "abc"),     # non-numeric
            ("--sweep", "--swing", "1e-999"),          # positive decimal rounds to zero
            ("--sweep", "--torque-scales", "1e-999"),  # positive decimal rounds to zero
            ("--sweep", "--shaft-offsets", "1e999"),   # decimal overflows float
            ("--sweep", "--torque-scales", "1e308"),   # wall projection overflows
            ("--sweep", "--rest-angle-offsets", "1e999"),  # decimal overflows float
            ("--sweep", "--shaft-offsets=-1e308", "--foam-tapes", "1e308"),  # stack-up overflows
        )
        for argv in cases:
            with self.subTest(argv=argv):
                result = run(*argv)
                self.assertEqual(result.returncode, 2)
                self.assertIn("INVALID", result.stderr)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
