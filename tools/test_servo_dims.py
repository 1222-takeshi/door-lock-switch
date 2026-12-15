from pathlib import Path
import subprocess
import sys
import unittest

NOMINAL = ("22.4", "22.2", "11.8", "5.2")
OPTIONS = ("--length", "--width", "--thickness", "--shaft-offset")


class ServoDimsTest(unittest.TestCase):
    def run_tool(self, values, code, *expected, absent=()):
        script = Path(__file__).with_name("servo_dims.py")
        args = [f"{o}={v}" for o, v in zip(OPTIONS, values) if v is not None]
        run = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True)
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, code, output)
        for fragment in expected:
            self.assertIn(fragment, output)
        for fragment in absent:
            self.assertNotIn(fragment, output)

    def test_cases(self):
        self.run_tool(NOMINAL, 0, "diff +0.0", "(none:", "OK:", "No fit is claimed", absent=("WARN",))
        # Exactly 1 mm is on the boundary, not over it.
        self.run_tool(("23.4", "21.2", "11.8", "5.2"), 0, "diff +1.0", "diff -1.0",
                      "-body_x1 = 46.4;", "+body_x1 = 47.4;", "-body_w_y = 22.2;",
                      "+body_w_y = 21.2;", absent=("> 1 mm", "WARN"))
        self.run_tool(("22.4", "22.2", "11.8", "6.21"), 3, "diff +1.01 > 1 mm", "WARN",
                      "+shaft_offset_y = 6.21;", "not an acceptance criterion", absent=("OK:",))
        self.run_tool(("20.0", "22.2", "11.8", "5.2"), 3, "diff -2.4 > 1 mm", "+body_x1 = 44.0;")
        self.run_tool(("22.4", "22.2", "11.8", "4.19"), 3, "diff -1.01 > 1 mm")
        self.run_tool(("22.4", "22.2", "11.8", "0"), 3, "diff -5.2 > 1 mm")

    def test_missing_and_invalid(self):
        for index, option in enumerate(OPTIONS):
            missing = [None if i == index else v for i, v in enumerate(NOMINAL)]
            self.run_tool(missing, 2, f"MISSING: {option}", absent=("OK:", "Proposed"))
        self.run_tool((None,) * 4, 2, *(f"MISSING: {o}" for o in OPTIONS))
        for bad in ("abc", "", "nan", "inf", "-inf", "0", "-1"):
            self.run_tool((bad, "22.2", "11.8", "5.2"), 2, "INVALID: --length", absent=("OK:",))
        self.run_tool(("22.4", "22.2", "11.8", "-0.1"), 2, "INVALID: --shaft-offset")


if __name__ == "__main__":
    unittest.main()
