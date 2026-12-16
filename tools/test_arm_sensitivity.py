from pathlib import Path
import subprocess
import sys
import unittest

SCRIPT = Path(__file__).with_name("arm_sensitivity.py")


def run(*args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True)


class ArmSensitivityTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
