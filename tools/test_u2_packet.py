import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_bench_log import ANALYZER, BOOT, TIMER, U2
from test_restore_log import ANALYZER as RESTORE, BOOT as R_BOOT, SLEEP as R_SLEEP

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

    def packet(self, lines=U2, meta=META, restore=None, restore_name="restore.txt"):
        self.meta.write_text(meta if isinstance(meta, str) else json.dumps(meta), encoding="utf-8")
        if lines is not None:
            self.capture.write_text("\n".join(lines), encoding="utf-8")
        extra = []
        if restore is not None:
            (self.directory / "restore.txt").write_text("\n".join(restore), encoding="utf-8")
        if restore is not None or restore_name != "restore.txt":
            extra = [restore_name]
        before = {p.name: p.read_bytes() for p in self.directory.iterdir()}
        run = subprocess.run([sys.executable, str(PACKET), self.meta.name, self.capture.name, *extra],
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

    def test_without_restore_log_output_is_unchanged(self):
        run = self.packet()
        self.assertNotIn("restore_log", run.stdout.replace("production_restore_log", ""))
        self.assertIn("Outcome: COMPLETE serial sequence\n", run.stdout)

    def test_restore_log_combined_outcomes(self):
        cases = ((U2, [R_BOOT, R_SLEEP], 0, "COMPLETE (serial capture: COMPLETE, restore log: COMPLETE)"),
                 (U2, [R_BOOT], 1, "INCOMPLETE (serial capture: COMPLETE, restore log: INCOMPLETE)"),
                 (U2[:-1], [R_BOOT, R_SLEEP], 1, "INCOMPLETE (serial capture: INCOMPLETE, restore log: COMPLETE)"),
                 (U2, [R_BOOT, R_BOOT], 3, "STOP (serial capture: COMPLETE, restore log: STOP)"),
                 ([BOOT, BOOT], [R_BOOT], 3, "STOP (serial capture: STOP, restore log: INCOMPLETE)"),
                 (U2[:-1], [R_BOOT, R_BOOT], 3, "STOP (serial capture: INCOMPLETE, restore log: STOP)"))
        for lines, restore, code, outcome in cases:
            with self.subTest(outcome=outcome):
                run = self.packet(lines, restore=restore)
                self.assertEqual(run.returncode, code, run.stdout + run.stderr)
                self.assertIn(f"Outcome: {outcome}\n", run.stdout)
                self.assertIn('restore_log_file: "restore.txt"', run.stdout)
                analyzer = subprocess.run([sys.executable, str(RESTORE), "-"], input="\n".join(restore),
                                          capture_output=True, encoding="utf-8", timeout=5)
                self.assertIn(f"restore_log.py (exit {analyzer.returncode})", run.stdout)
                self.assertTrue(run.stdout.endswith(analyzer.stdout))

    def test_synthetic_restore_log_is_never_physical(self):
        for restore in ([R_BOOT, R_SLEEP], [R_BOOT, R_BOOT], [R_BOOT]):
            with self.subTest(restore=restore):
                run = self.packet(meta=dict(META, synthetic=True), restore=restore)
                self.assertEqual(run.returncode, 4, run.stdout + run.stderr)
                self.assertIn("Outcome: SYNTHETIC example. No physical result is established.", run.stdout)
                self.assertNotIn("PASS", run.stdout)

    def test_reset_survives_log_decoding_in_either_input(self):
        for reset in ("noise\rRebooting...", "\ufeffRebooting..."):
            for source in ("capture", "restore"):
                with self.subTest(reset=reset, source=source):
                    capture, restore = list(U2), [R_BOOT, R_SLEEP]
                    (capture if source == "capture" else restore).insert(0, reset)
                    run = self.packet(capture, restore=restore)
                    self.assertEqual(run.returncode, 3, run.stdout + run.stderr)
                    self.assertIn("Outcome: STOP", run.stdout)
                    self.assertIn("ESP32 reset evidence", run.stdout)

    def test_synthetic_restore_log_label_conflict(self):
        run = self.packet(restore=["# SYNTHETIC", R_BOOT, R_SLEEP])
        self.assertEqual(run.returncode, 2, run.stdout)
        self.assertIn("restore log says SYNTHETIC", run.stdout)
        self.assertNotIn("Outcome", run.stdout)
        run = self.packet(meta=dict(META, synthetic=True), restore=["# SYNTHETIC", R_BOOT, R_SLEEP])
        self.assertEqual(run.returncode, 4, run.stdout)

    def test_missing_restore_log(self):
        run = self.packet(restore_name="missing.txt")
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn("restore log must be a saved file", run.stdout)


if __name__ == "__main__":
    unittest.main()
