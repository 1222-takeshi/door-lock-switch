from pathlib import Path
import subprocess
import sys
import unittest

FLAGS = ("u2-pass", "production-restored", "power-off-rewiring", "resistors",
         "button", "servo-leads", "common-ground", "external-5v-off", "photo-review")


def run(*flags):
    script = Path(__file__).with_name("stage_b_checklist.py")
    done = subprocess.run([sys.executable, "-I", str(script), *flags],
                          capture_output=True, text=True)
    return done.returncode, done.stdout + done.stderr


class StageBChecklistTest(unittest.TestCase):
    def test_nothing_confirmed(self):
        code, out = run()
        self.assertEqual(code, 2, out)
        for flag in FLAGS:
            self.assertIn(f"PENDING: --{flag}", out)
        self.assertIn("NOT READY", out)
        self.assertNotIn("CONFIRMED", out)

    def test_each_missing_blocks(self):
        for missing in FLAGS:
            with self.subTest(missing=missing):
                code, out = run(*(f"--{f}" for f in FLAGS if f != missing))
                self.assertEqual(code, 2, out)
                self.assertIn(f"PENDING: --{missing}", out)
                self.assertIn("NOT READY", out)

    def test_all_confirmed_makes_no_physical_claim(self):
        code, out = run(*(f"--{f}" for f in FLAGS))
        self.assertEqual(code, 0, out)
        self.assertNotIn("PENDING", out)
        self.assertIn("All supplied confirmations present", out)
        self.assertIn("not verified by this tool", out)
        self.assertIn("servo power OFF", out)
        self.assertIn("explicit instructions", out)
        self.assertNotIn("NOT READY", out)

    def test_resume_note_always_printed(self):
        for flags in ((), tuple(f"--{f}" for f in FLAGS)):
            _, out = run(*flags)
            self.assertIn("Confirmations are per run", out)
            self.assertIn("earlier runs do not carry over", out)

    def test_unknown_argument_rejected(self):
        code, _ = run("--servo-power-on")
        self.assertEqual(code, 2)

    def test_repeated_flag_rejected(self):
        code, out = run("--u2-pass", "--u2-pass")
        self.assertEqual(code, 2, out)
        self.assertIn("repeated flag", out)
        self.assertNotIn("CONFIRMED", out)

    def test_external_supply_requires_explicit_off(self):
        code, out = run(*(f"--{f}" for f in FLAGS if f != "external-5v-off"), "--external-5v")
        self.assertEqual(code, 2, out)
        self.assertNotIn("All supplied confirmations present", out)


if __name__ == "__main__":
    unittest.main()
