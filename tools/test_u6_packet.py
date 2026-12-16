import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PACKET = Path(__file__).resolve().with_name("u6_packet.py")
VALIDATOR = PACKET.with_name("u6_record.py")
RECORD = dict(direction_a="lower", upper_press_sign=-1, swing_deg=[13, 13],
              trials=20, toggles_ok=20, double_toggles=0, manual_ok=True,
              pad_drag=False, clearance_mm=[0.01, 2], force_n=[0, 1000],
              supply="USB", reset_seen=False, boot_log_captured=True,
              boot_log="press.log")
META = dict(synthetic=False, photo="rig.jpg", video="20 cycles.mp4")


class U6PacketTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cwd = Path(directory.name)
        self.meta = self.cwd / "metadata.json"
        self.record = self.cwd / "final record.json"

    def write_inputs(self, record=RECORD, meta=META):
        for path, value in ((self.record, record), (self.meta, meta)):
            path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")

    def packet(self):
        before = {p.name: p.read_bytes() for p in self.cwd.iterdir() if p.is_file()}
        run = subprocess.run([sys.executable, str(PACKET), self.meta.name, self.record.name],
                             cwd=self.cwd, capture_output=True, encoding="utf-8", timeout=5)
        self.assertEqual({p.name: p.read_bytes() for p in self.cwd.iterdir() if p.is_file()}, before)
        self.assertEqual(run.stderr, "")
        return run

    def test_validator_outcomes_and_diagnostics(self):
        cases = (
            ({}, 0, "PASS: recorded U6 bench criteria", "Tip force (N), upper/lower: 0 / 1000"),
            (dict(swing_deg=[12.5, 17]), 0, "No firmware proposal"),
            (dict(trials=19, toggles_ok=19), 2, "INCOMPLETE: trials"),
            (dict(toggles_ok=19, double_toggles=1), 3, "FAIL: 1 double toggle"),
            (dict(manual_ok=False, pad_drag=True, clearance_mm=[0, 2]), 3,
             "FAIL: rest clearance", "FAIL: manual operation", "FAIL: pad drag"),
            (dict(reset_seen=True, boot_log=""), 2, "STOP: reset", "INVALID: boot_log"),
            (dict(reset_seen=True), 3, "STOP: reset"),
        )
        for changes, code, *diagnostics in cases:
            with self.subTest(changes=changes):
                self.write_inputs(dict(RECORD, **changes))
                run = self.packet()
                direct = subprocess.run([sys.executable, str(VALIDATOR), str(self.record)],
                                        capture_output=True, encoding="utf-8", timeout=5)
                self.assertEqual(direct.returncode, code)
                self.assertEqual(run.returncode, code, run.stdout)
                self.assertTrue(run.stdout.endswith(direct.stdout), run.stdout)
                for diagnostic in diagnostics:
                    self.assertIn(diagnostic, run.stdout)
                for reference in (self.record.name, META["photo"], META["video"], "docs/U6_RECORD.md"):
                    self.assertIn(reference, run.stdout)

    def test_synthetic_never_has_a_physical_outcome(self):
        for changes, diagnostic in (({}, "PASS: recorded U6 bench criteria"),
                                    (dict(reset_seen=True), "STOP: reset"),
                                    (dict(trials=0, toggles_ok=0), "INCOMPLETE: trials")):
            with self.subTest(changes=changes):
                self.write_inputs(dict(RECORD, **changes, note="SYNTHETIC"), dict(META, synthetic=True))
                run = self.packet()
                self.assertEqual(run.returncode, 4, run.stdout)
                self.assertIn("Outcome: SYNTHETIC example. No physical result is established.", run.stdout)
                self.assertIn(f"  {diagnostic}", run.stdout)

        self.write_inputs(dict(RECORD, note="SYNTHETIC"))
        run = self.packet()
        self.assertEqual(run.returncode, 2, run.stdout)
        self.assertIn("SYNTHETIC", run.stdout)
        self.assertNotIn("PASS", run.stdout)

    def test_invalid_inputs_and_optional_references(self):
        for record, meta, diagnostic in (
            (dict(RECORD, synthetic=True), META, "synthetic"),
            (RECORD, {"synthetic": "false"}, "synthetic must be a boolean"),
            (RECORD, '{"synthetic": true, "synthetic": false}', "duplicate field synthetic"),
            ('{"trials": 20, "trials": 19}', dict(META, synthetic=True), "duplicate field trials"),
        ):
            with self.subTest(diagnostic=diagnostic):
                self.write_inputs(record, meta)
                run = self.packet()
                self.assertEqual(run.returncode, 2, run.stdout)
                self.assertIn(diagnostic, run.stdout)

        self.write_inputs(meta={"synthetic": False})
        self.assertEqual(self.packet().returncode, 0)
        self.record.unlink()
        run = self.packet()
        self.assertEqual(run.returncode, 2, run.stdout)
        self.assertIn("record must be a saved file", run.stdout)


if __name__ == "__main__":
    unittest.main()
