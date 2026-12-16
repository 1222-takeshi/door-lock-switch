import json
from pathlib import Path
import subprocess
import sys
import unittest


class U4CurrentTest(unittest.TestCase):
    def test_records(self):
        row = dict(wiring="Board alone", photo="a.jpg", supply_path="VIN via diode",
                   supply_v=5, meter="Bench DMM", meter_range="20 mA",
                   steady_ma=0.2, readings_ma=[0.2] * 5)
        b = dict(row, wiring="Divider restored", photo="b.jpg")
        c = dict(b, wiring="FET and unpowered servo restored", photo="c.jpg")
        record = dict(a=row, b=b, c="not built")
        timer = dict(configuration="c", peak_ma=120, duration_s=0.5, flash_main_restored=True)
        cases = (
            (record, 0, "a PASS", "c NOT BUILT", "standing drain only",
         "= sleep 4.8 + timer 0 + light 0 + notifications 0 mAh/day"),
            (dict(record, b=dict(b, steady_ma=1.0)), 1, "b CONDITIONAL"),
            (dict(record, b=dict(b, steady_ma=0.201)), 1, "b CONDITIONAL"),
            (dict(record, b=dict(b, readings_ma=[0.2] * 4 + [1.001])), 3, "b FAIL"),
            (dict(record, a=dict(row, steady_ma=[0.1, 1.01])), 3, "a FAIL"),
            (dict(a=row, b=b), 2, "MISSING c"),
            (dict(a=row, c="not built"), 2, "MISSING b"),
            (dict(record, c=dict(wiring="FET")), 2, "MISSING c."),
            (dict(record, a={k: v for k, v in row.items() if k != "meter_range"}),
             2, "MISSING a.meter_range"),
            (dict(record, a=dict(row, supply_v=True)), 2, "INVALID a.supply_v"),
            (dict(record, a=dict(row, readings_ma=[0.2] * 4)), 2, "INVALID a.readings_ma"),
            (dict(record, a=dict(row, steady_ma=-0.1)), 2, "INVALID a.steady_ma"),
            (dict(record, a=dict(row, steady_ma=float("nan"))), 2, "INVALID a.steady_ma"),
            (dict(record, a=dict(row, steady_ma=[0.4, 0.2])), 2, "INVALID a.steady_ma"),
            (dict(record, c=c, timer=timer), 0, "c PASS", "120 mA", "0.5 s"),
            (dict(record, timer=timer), 2, "INVALID timer.configuration"),
            (dict(record, timer=dict(timer, configuration="b")), 0, "b timer", "120 mA", "0.5 s"),
            (dict(record, usage=dict(light_presses_per_day=5)), 2, "MISSING usage.notifications_per_day"),
            (dict(record, a=dict(row, steady_ma=[0.1, 0.2]),
                  usage=dict(light_presses_per_day=5, notifications_per_day=2)),
             0, "8.6 mAh/day -> 232.6 / 220.9 days",
             "= sleep 2.4 + timer 1.2 + light 2.0 + notifications 3.0 mAh/day", "no self-discharge", "11.0 mAh/day -> 181.8 / 172.7 days"),
        )
        for payload, code, *expected in cases:
            with self.subTest(payload=payload):
                command = [sys.executable, str(Path(__file__).with_name("u4_current.py")), "-"]
                run = subprocess.run(command, input=json.dumps(payload), capture_output=True, text=True)
                output = run.stdout + run.stderr
                self.assertEqual(run.returncode, code, output)
                for fragment in expected:
                    self.assertIn(fragment, output)


if __name__ == "__main__":
    unittest.main()
