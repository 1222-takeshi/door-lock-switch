import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_bench_log import ANALYZER, BOOT, TIMER, U2

PACKET = Path(__file__).resolve().with_name("u2_packet.py")
META = {"commit": "2168ba9", "board": "ESP32 board marking", "port": "/dev/ttyUSB0",
        "photo": "photos/wiring.jpg", "production_restore_log": "logs/flash-main.txt",
        "synthetic": False}


class U2PacketTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.meta = self.directory / "meta.json"
        self.capture = self.directory / "capture with spaces.txt"

    def packet(self, lines=U2, meta=META):
        self.meta.write_text(meta if isinstance(meta, str) else json.dumps(meta), encoding="utf-8")
        if lines is not None:
            self.capture.write_text("\n".join(lines), encoding="utf-8")
        before = {p.name: p.read_bytes() for p in self.directory.iterdir()}
        run = subprocess.run([sys.executable, str(PACKET), self.meta.name, self.capture.name],
                             cwd=self.directory, capture_output=True, encoding="utf-8", timeout=5)
        self.assertEqual({p.name: p.read_bytes() for p in self.directory.iterdir()}, before)
        return run

    def test_complete_references_and_analyzer_output(self):
        run = self.packet()
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(run.stderr, "")
        for reference in (*list(META.values())[:-1], self.capture.name):
            self.assertIn(reference, run.stdout)
        self.assertIn("Physical behavior requires observation.", run.stdout)
        self.assertIn("100.250 s", run.stdout)

    def test_analyzer_results(self):
        for lines, code, result in (([*U2[:7], TIMER, *U2[8:]], 0, "unavailable"),
                                    (U2[:-1], 1, "INCOMPLETE"),
                                    ([BOOT, BOOT], 3, "STOP")):
            with self.subTest(result=result):
                run = self.packet(lines)
                analyzer = subprocess.run([sys.executable, str(ANALYZER), "u2", str(self.capture)],
                                          capture_output=True, encoding="utf-8", timeout=5)
                self.assertEqual(run.returncode, code, run.stdout + run.stderr)
                self.assertIn(result, run.stdout)
                self.assertTrue(run.stdout.endswith(analyzer.stdout))

    def test_synthetic_complete(self):
        run = self.packet(meta=dict(META, synthetic=True))
        self.assertEqual(run.returncode, 4, run.stdout + run.stderr)
        self.assertIn("SYNTHETIC", run.stdout)
        self.assertIn("COMPLETE U2 log sequence", run.stdout)
        self.assertNotIn("PASS", run.stdout)

    def test_conflicting_synthetic_flags(self):
        conflicting = '{"synthetic": true,' + json.dumps(META)[1:]
        run = self.packet(meta=conflicting)
        self.assertEqual(run.returncode, 2, run.stdout)
        self.assertIn("duplicate field synthetic", run.stdout)

    def test_invalid_inputs(self):
        cases = ((None, META, "capture"),
                 (U2, dict(META, synthetic="false"), "synthetic"),
                 (U2, dict(META, production_restore_log="  "), "production_restore_log"),
                 (["# SYNTHETIC", *U2], META, "SYNTHETIC"))
        for lines, meta, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                run = self.packet(lines, meta)
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                self.assertIn(diagnostic, run.stdout)


if __name__ == "__main__":
    unittest.main()
