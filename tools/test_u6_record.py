import json
from pathlib import Path
import subprocess
import sys
import unittest


class U6RecordTest(unittest.TestCase):
    def test_records(self):
        record = dict(direction_a="lower", upper_press_sign=-1, swing_deg=[13, 13],
                      trials=20, toggles_ok=20, double_toggles=0, manual_ok=True,
                      pad_drag=False, clearance_mm=[0.01, 2], force_n=[0, 1.2],
                      supply="USB", reset_seen=False, boot_log_captured=True,
                      boot_log="synthetic-press.log")
        cases = (
            ({}, 0, "PASS", "lower: measured 1.2 N = 0.22 x the 5.5 N", "0.30-0.60 x the 2-4 N",
             "changes no criterion", "LIGHT_PRESS_DELTA_DEG = 13", "LIGHT_UPPER_PRESS_SIGN = -1"),
            (dict(direction_a="upper", upper_press_sign=1), 0, "LIGHT_UPPER_PRESS_SIGN = +1"),
            (dict(trials=19, toggles_ok=19), 2, "INCOMPLETE: trials"),
            (dict(trials=21, toggles_ok=21), 2, "INCOMPLETE: trials"),
            (dict(toggles_ok=19), 3, "FAIL: 19/20 single-toggle trials"),
            (dict(toggles_ok=19, double_toggles=1), 3, "FAIL: 1 double toggle"),
            (dict(manual_ok=False), 3, "FAIL: manual operation"),
            (dict(pad_drag=True), 3, "FAIL: pad drag"),
            (dict(clearance_mm=[0, -0.1]), 3, "FAIL: rest clearance"),
            (dict(reset_seen=True, boot_log="Brownout detector was triggered"), 3, "STOP: reset"),
            (dict(reset_seen=True, boot_log=""), 2, "STOP: reset", "INVALID: boot_log"),
            (dict(boot_log_captured=False), 2, "INCOMPLETE: boot_log_captured"),
            (dict(upper_press_sign=1), 2, "INVALID: upper_press_sign"),
            (dict(upper_press_sign=True), 2, "INVALID: upper_press_sign"),
            (dict(toggles_ok=21), 2, "INVALID: toggles_ok"),
            (dict(double_toggles=1), 2, "INVALID: double_toggles"),
            (dict(force_n=[float("nan"), 1]), 2, "INVALID: force_n"),
            (dict(supply="unknown"), 2, "INVALID: supply"),
            (dict(swing_deg=[0, 13]), 2, "INVALID: swing_deg"),
            (dict(swing_deg=[13, 15]), 0, "PASS", "No firmware proposal"),
            (dict(swing_deg=[13.25, 13.25]), 0, "PASS", "No firmware proposal"),
            (dict(swing_deg=[17, 17]), 0, "PASS", "No firmware proposal"),
        )
        for changes, code, *expected in cases:
            with self.subTest(changes=changes):
                self.check(json.dumps(dict(record, **changes)), code, *expected)
        for field in record:
            with self.subTest(missing=field):
                self.check(json.dumps({k: v for k, v in record.items() if k != field}),
                           2, f"MISSING: {field}")
        self.check('{"trials": 20, "trials": 19}', 2, "duplicate field trials")

    def check(self, payload, code, *expected):
        script = Path(__file__).with_name("u6_record.py")
        run = subprocess.run([sys.executable, str(script), "-"], input=payload,
                             capture_output=True, text=True)
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, code, output)
        for fragment in expected:
            self.assertIn(fragment, output)
        if code or "No firmware proposal" in expected:
            self.assertNotIn("LIGHT_PRESS_DELTA_DEG =", output)
            self.assertNotIn("LIGHT_UPPER_PRESS_SIGN =", output)
        if code:
            self.assertNotIn("PASS", output)


if __name__ == "__main__":
    unittest.main()
