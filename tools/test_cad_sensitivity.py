from pathlib import Path
import subprocess
import sys
import unittest

SCRIPT = Path(__file__).with_name("cad_sensitivity.py")


def run(*args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True)


class CadSensitivityTest(unittest.TestCase):
    def test_default(self):
        out = run()
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        self.assertIn("body +X end to end cheek: 0.2", text)  # 46.6 - 46.4
        self.assertIn("body bottom to base top: 0.0", text)    # -5.9 - -5.9
        self.assertIn("body length (X) +1:", text)
        self.assertIn("body +X end to end cheek: -0.8 (-1.0)", text)
        self.assertIn("shaft offset +1:", text)
        self.assertIn("body +Y face to far tie slot: -0.5 (-1.0)", text)
        self.assertIn("not a tolerance", text)
        for word in ("PASS", "FAIL", "WARN", "OK:"):
            self.assertNotIn(word, text)

    def test_delta_and_invalid(self):
        self.assertIn("body length (X) +0.2:", run("--delta", "0.2").stdout)
        for bad in ("0", "-1", "abc", "nan", "inf"):
            result = run("--delta", bad)
            self.assertEqual(result.returncode, 2, bad)
            self.assertIn("INVALID", result.stderr + result.stdout)


if __name__ == "__main__":
    unittest.main()
