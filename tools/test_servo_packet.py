import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PACKET = Path(__file__).resolve().with_name("servo_packet.py")
REC = {"synthetic": False, "commit": "e2f587c", "servo_model": "9 g servo",
       "caliper": "digital caliper", "photo": "photos/servo.jpg",
       "length": 22.4, "width": "22.2", "thickness": 11.8, "shaft_offset": 5.2}


class ServoPacketTest(unittest.TestCase):
    def packet(self, record=REC):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = Path(tmp.name)
        (directory / "record.json").write_text(
            record if isinstance(record, str) else json.dumps(record), encoding="utf-8")
        before = {p.name: p.read_bytes() for p in directory.iterdir()}
        run = subprocess.run([sys.executable, str(PACKET), "record.json"], cwd=directory,
                             capture_output=True, encoding="utf-8", timeout=10)
        self.assertEqual({p.name: p.read_bytes() for p in directory.iterdir()}, before)
        return run

    def test_within_boundary(self):
        run = self.packet()
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        for text in ("photos/servo.jpg", "e2f587c", "diff +0.0", "No fit is claimed"):
            self.assertIn(text, run.stdout)
        self.assertNotIn("WARN", run.stdout)

    def test_warning(self):
        run = self.packet(dict(REC, shaft_offset=6.21))
        self.assertEqual(run.returncode, 3, run.stdout + run.stderr)
        self.assertIn("diff +1.01 > 1 mm", run.stdout)
        self.assertIn("WARN", run.stdout)

    def test_synthetic_never_fit(self):
        for record in (REC, dict(REC, length=20.0)):
            run = self.packet(dict(record, synthetic=True))
            self.assertEqual(run.returncode, 4, run.stdout + run.stderr)
            self.assertIn("Outcome: SYNTHETIC example", run.stdout)
            self.assertNotIn("Outcome: All differences", run.stdout)

    def test_invalid(self):
        bad = {k: v for k, v in REC.items() if k != "photo"}
        cases = (("{" + '"synthetic": true,' + json.dumps(REC)[1:], "duplicate field synthetic"),
                 (dict(REC, synthetic="false"), "synthetic"),
                 (dict(REC, caliper=" "), "caliper"),
                 (bad, "photo"),
                 (dict(REC, length=True), "length"),
                 (dict(REC, width=None), "width"),
                 (dict(REC, thickness="nan"), "INVALID: --thickness"),
                 (dict(REC, length="-1"), "INVALID: --length"),
                 (dict(REC, length="--help"), "INVALID: --length"),
                 ("[]", "JSON object"), ("{", "INVALID"))
        for record, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                run = self.packet(record)
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                self.assertIn(diagnostic, run.stdout)

    def test_missing_file(self):
        run = subprocess.run([sys.executable, str(PACKET), "/nonexistent/x.json"],
                             capture_output=True, encoding="utf-8", timeout=10)
        self.assertEqual(run.returncode, 2)


if __name__ == "__main__":
    unittest.main()
