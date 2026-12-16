import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


TOOLS = Path(__file__).resolve().parent
ROW = dict(wiring="Board alone", photo="photos/a.jpg", supply_path="VIN via diode",
           supply_v=5, meter="Bench DMM", meter_range="20 mA", led="off", ldo="marked",
           steady_ma=0.2, readings_ma=[0.2] * 5)
RECORD = dict(synthetic=False, a=ROW,
              b=dict(ROW, wiring="Divider restored", photo="photos/b.jpg"), c="not built")


class U4PacketTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.record = self.directory / "record with spaces.json"

    def run_packet(self, path=None):
        before = {p.name: p.read_bytes() for p in self.directory.iterdir() if p.is_file()}
        run = subprocess.run([sys.executable, str(TOOLS / "u4_packet.py"), path or self.record.name],
                             cwd=self.directory, capture_output=True, encoding="utf-8", timeout=5)
        self.assertEqual(sorted(p.name for p in self.directory.iterdir()), sorted(before))
        self.assertEqual({p.name: p.read_bytes() for p in self.directory.iterdir()}, before)
        return run

    def test_documented_configurations_and_analyzer_bands(self):
        c = dict(ROW, wiring="FET circuit connected, servo unpowered", photo="photos/c.jpg")
        timer = dict(configuration="c", peak_ma=120, duration_s=0.5, flash_main_restored=True)
        for changes, code, band, fragments in (
            ({}, 0, "PASS", ("c NOT BUILT", "photos/a.jpg", "photos/b.jpg")),
            (dict(b=dict(RECORD["b"], steady_ma=[0.2, 1.0])), 1, "CONDITIONAL", ("b CONDITIONAL",)),
            (dict(c=dict(c, readings_ma=[0.2] * 4 + [1.0001]), timer=timer), 3, "FAIL",
             ("photos/c.jpg", "servo unpowered", "120 mA peak", "0.5 s", "flash_main_restored: true")),
        ):
            with self.subTest(band=band):
                self.record.write_text(json.dumps(dict(RECORD, **changes)), encoding="utf-8")
                analyzer = subprocess.run([sys.executable, str(TOOLS / "u4_current.py"), str(self.record)],
                                          capture_output=True, encoding="utf-8", timeout=5)
                run = self.run_packet()
                self.assertEqual(run.returncode, code, run.stderr)
                self.assertEqual(analyzer.returncode, code, analyzer.stderr)
                self.assertEqual(run.stderr, "")
                for fragment in (f"Outcome: {band}", "Board alone", "Divider restored", "VIN via diode",
                                 "20 mA", "Bench DMM", self.record.name, *fragments):
                    self.assertIn(fragment, run.stdout)
                self.assertTrue(run.stdout.endswith(analyzer.stdout))

    def test_synthetic_always_has_example_outcome(self):
        for current in (0.2, 1.0, 1.001):
            with self.subTest(current=current):
                self.record.write_text(json.dumps(dict(RECORD, synthetic=True, a=dict(ROW, steady_ma=current))),
                                       encoding="utf-8")
                run = self.run_packet()
                self.assertEqual(run.returncode, 4, run.stderr)
                self.assertIn("Outcome: SYNTHETIC", run.stdout)
                self.assertIn("No physical result is established", run.stdout)
                self.assertIn("Synthetic example analysis", run.stdout)

    def test_invalid_input_produces_no_packet(self):
        cases = (
            (None, "saved file"),
            ("{", "JSON"),
            (json.dumps({k: v for k, v in RECORD.items() if k != "synthetic"}), "synthetic"),
            (json.dumps(dict(RECORD, synthetic="false")), "synthetic"),
            (json.dumps(dict(RECORD, note="SYNTHETIC example")), "SYNTHETIC"),
            (json.dumps(RECORD).replace('"synthetic": false', '"synthetic": true, "synthetic": false'),
             "synthetic"),
            (json.dumps(dict(RECORD, b={})), "MISSING b.wiring"),
            (json.dumps(dict(RECORD, synthetic=True, c=None)), "INVALID c"),
        )
        for data, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                if data is not None:
                    self.record.write_text(data, encoding="utf-8")
                run = self.run_packet()
                self.assertEqual(run.returncode, 2, run.stderr)
                self.assertEqual(run.stdout, "")
                self.assertIn(diagnostic, run.stderr)

    def test_device_is_rejected(self):
        run = self.run_packet(os.devnull)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn("saved file", run.stderr)
        self.assertEqual(run.stdout, "")


if __name__ == "__main__":
    unittest.main()
