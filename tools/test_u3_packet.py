import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_bench_log import ANALYZER, SKIP, U3

PACKET = Path(__file__).resolve().with_name("u3_packet.py")
META = {
    "commit": "c40a021", "board": "ESP32 board marking", "port": "/dev/ttyUSB0",
    "u2_record": "u2.txt", "production_restore_log": "logs/restore.txt",
    "stage_b_checklist": "stage-b.txt", "photo": "wiring.jpg", "video": "horn.mov",
    "first_press_direction": "clockwise", "supply": "bench supply label", "synthetic": False,
}


class U3PacketTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.meta = self.directory / "meta.json"
        self.capture = self.directory / "capture with spaces.txt"

    def packet(self, lines=U3, meta=META):
        self.meta.write_text(meta if isinstance(meta, str) else json.dumps(meta), encoding="utf-8")
        if lines is not None:
            self.capture.write_text("\n".join(lines), encoding="utf-8")
        before = {p.name: p.read_bytes() for p in self.directory.iterdir()}
        run = subprocess.run([sys.executable, str(PACKET), self.meta.name, self.capture.name],
                             cwd=self.directory, capture_output=True, encoding="utf-8", timeout=5)
        self.assertEqual({p.name: p.read_bytes() for p in self.directory.iterdir()}, before)
        self.assertEqual(run.stderr, "")
        return run

    def test_complete_keeps_stage_b_references_and_physical_observations_separate(self):
        run = self.packet()
        self.assertEqual(run.returncode, 0, run.stdout)
        self.assertIn("COMPLETE serial sequence", run.stdout)
        references, observations = run.stdout.split("Physical observations")
        for key in ("commit", "board", "port", "u2_record", "production_restore_log",
                    "stage_b_checklist", "photo", "video"):
            self.assertIn(f"{key}: {json.dumps(META[key])}", references)
        self.assertIn(self.capture.name, references)
        self.assertIn("docs/BENCH_WIRING.md", references)
        self.assertIn("docs/BENCH_QUICKSTART.md", references)
        for item in ("clockwise", "bench supply label", "centre", "without a tap", "released"):
            self.assertIn(item, observations)
        self.assertIn("Confirm separately", observations)
        self.assertNotIn("PASS", run.stdout)

    def test_analyzer_output_and_exit_codes(self):
        for lines, code in ((U3, 0), (U3[3:], 0), (U3[:-1], 1), ([*U3, SKIP], 3)):
            with self.subTest(code=code, lines=lines):
                run = self.packet(lines)
                analyzer = subprocess.run([sys.executable, str(ANALYZER), "u3", str(self.capture)],
                                          capture_output=True, encoding="utf-8", timeout=5)
                self.assertEqual(run.returncode, code, run.stdout)
                self.assertEqual(analyzer.returncode, code, analyzer.stdout)
                self.assertTrue(run.stdout.endswith(analyzer.stdout))

    def test_synthetic_preserves_diagnostics_without_a_physical_result(self):
        for lines, result in ((U3, "COMPLETE U3 log sequence"), (U3[:-1], "INCOMPLETE"),
                              ([*U3, SKIP], "STOP")):
            with self.subTest(result=result):
                run = self.packet(["# SYNTHETIC", *lines], dict(META, synthetic=True))
                self.assertEqual(run.returncode, 4, run.stdout)
                self.assertIn("SYNTHETIC example. No physical result is established.", run.stdout)
                self.assertIn(result, run.stdout)
                self.assertNotIn("PASS", run.stdout)

    def test_conflicting_synthetic_flags(self):
        conflicting = '{"synthetic": true,' + json.dumps(META)[1:]
        run = self.packet(meta=conflicting)
        self.assertEqual(run.returncode, 2, run.stdout)
        self.assertIn("duplicate field synthetic", run.stdout)

    def test_invalid_inputs(self):
        cases = ((None, META, "capture"), (U3, [], "JSON object"),
                 (U3, dict(META, synthetic="false"), "synthetic"),
                 (["# SYNTHETIC", *U3], META, "SYNTHETIC"))
        for lines, meta, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                run = self.packet(lines, meta)
                self.assertEqual(run.returncode, 2, run.stdout)
                self.assertIn(diagnostic, run.stdout)
        for key in META.keys() - {"synthetic"}:
            with self.subTest(key=key):
                run = self.packet(meta=dict(META, **{key: "  "}))
                self.assertEqual(run.returncode, 2, run.stdout)
                self.assertIn(key, run.stdout)


if __name__ == "__main__":
    unittest.main()
