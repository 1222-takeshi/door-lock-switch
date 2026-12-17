"""U4 recorder rehearsals with scripted answers and saved synthetic files."""

from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from session_recorder import open_session
from test_u4_packet import RECORD, ROW
from u4_session import record_u4


TOOLS = Path(__file__).resolve().parent
ENV = {**os.environ, "PATH": "/usr/bin:/bin"}


class U4SessionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.directory = self.root / "run"
        self.photo = self.root / "bench photo.jpg"
        self.photo.write_bytes(b"SYNTHETIC bench photo")

    def cli(self, answers=(), *options, resume=None):
        if resume is None:
            resume = self.directory.exists()
        location = ["--resume", str(self.directory)] if resume else ["--unit", "U4", "--run-dir", str(self.directory)]
        run = subprocess.run([sys.executable, "-B", str(TOOLS / "session_recorder.py"),
                              "--mode", "synthetic", *location, *options],
                             env=ENV, input="\n".join(answers) + "\n" if answers else "",
                             capture_output=True, text=True, timeout=10)
        self.assertTrue(run.stdout, run.stderr)
        return json.loads(run.stdout), run.returncode, run.stderr

    def config(self, readings=("0.2",) * 5, steady=("steady", "0.2")):
        return ["yes", "yes", ROW["wiring"], ROW["supply_path"], "5", ROW["meter"],
                ROW["meter_range"], str(self.photo), "off", "marked", "yes", *readings, *steady]

    def record(self, report):
        return json.loads((self.directory / report["record"]).read_bytes(), parse_float=Decimal)

    def events(self):
        return [json.loads(line) for line in (self.directory / "journal.jsonl").read_text().splitlines()]

    def test_not_built_handoff_matches_offline_packet(self):
        report, code, stderr = self.cli(["yes", *self.config(),
                                         *self.config(steady=("range", "0.2", "1.0")),
                                         "not built", "skipped"])
        self.assertEqual(code, 0, stderr)
        self.assertEqual(report["state"], "handoff ready")
        self.assertEqual(report["missing"], {})
        record = self.record(report)
        self.assertIs(record["synthetic"], True)
        self.assertEqual((record["c"], record["timer"]), ("not built", "skipped"))
        self.assertEqual(record["b"]["steady_ma"], [Decimal("0.2"), Decimal("1.0")])
        for name in "ab":
            self.assertEqual((self.directory / record[name]["photo"]).read_bytes(), self.photo.read_bytes())
        direct = subprocess.run([sys.executable, "-IB", str(TOOLS / "u4_packet.py"), report["record"]],
                                cwd=self.directory, env=ENV, capture_output=True, timeout=5)
        self.assertEqual(report["packets"], {"U4.packet": direct.returncode})
        self.assertEqual((self.directory / report["packet"]).read_bytes(), direct.stdout)
        self.assertIn(b"a PASS", direct.stdout)
        self.assertIn(b"b CONDITIONAL", direct.stdout)

    def test_measured_c_timer_requires_restore_and_reuses_committed_outputs(self):
        self.cli(["yes", *self.config(), *self.config(), "measured", *self.config(), "measure", "no"])
        report, code, stderr = self.cli(["yes", "yes", "yes", "measured", "120", "0.50", "yes", "no"])
        self.assertEqual(code, 1, stderr)
        self.assertIn("servo supply off", stderr)
        self.assertEqual(report["restore"], "pending")
        self.assertEqual(report["missing"], {"U4.timer.flash_main_restored": "unconfirmed restore"})
        self.assertEqual(report["packets"], {"U4.packet": 4})
        self.assertNotIn("timer", self.record(report))
        events = self.events()
        pending = next(e["seq"] for e in events if e["event"] == "restore" and e["state"] == "pending")
        sleep = next(e["seq"] for e in events if e.get("role") == "U4.timer.temporary_sleep")
        self.assertLess(pending, sleep)
        declined, code, stderr = self.cli(["no"], "--restore", "confirmed")
        self.assertEqual(code, 1, stderr)
        self.assertEqual(declined["restore"], "pending")
        self.assertNotIn("confirm all done", stderr.lower())
        ready, code, stderr = self.cli(["yes", "yes"], "--restore", "confirmed")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.record(ready)["timer"], dict(configuration="c", peak_ma=120,
                         duration_s=Decimal("0.50"), flash_main_restored=True))
        self.assertNotEqual(ready["record"], report["record"])
        self.assertIn(b"120 mA peak", (self.directory / ready["packet"]).read_bytes())
        self.assertEqual(self.cli()[0], ready)

    def test_resume_reconfirms_gates_and_restarts_the_whole_window(self):
        partial = self.config(readings=("0.1", "0.12", "/pause"), steady=())
        report, code, stderr = self.cli(["yes", *self.config(), *partial])
        self.assertEqual(code, 1, stderr)
        self.assertIn("U4.b.readings_ma.1", report["missing"])
        refused, code, stderr = self.cli(["yes", "no"])
        self.assertEqual(code, 1, stderr)
        self.assertEqual(refused["missing"]["U4.b.setup"], "unconfirmed gate")
        self.assertNotIn("Minute 1", stderr)
        ready, code, stderr = self.cli(["yes", "yes", "yes", *(["0.19"] * 5), "steady", "0.191",
                                        "not built", "not measurable"])
        self.assertEqual(code, 0, stderr)
        self.assertIn("Minute 1", stderr)
        self.assertEqual(self.record(ready)["b"]["readings_ma"], [Decimal("0.19")] * 5)
        self.assertEqual(self.record(ready)["timer"], "not measurable")
        readings = {e["role"]: e["value"] for e in self.events() if ".readings_ma." in e.get("role", "")}
        self.assertEqual(readings["U4.b.window_1.readings_ma.2"], "0.12")
        self.assertEqual(readings["U4.b.window_2.readings_ma.1"], "0.19")
        self.assertEqual(sum(e.get("role") == "U4.a.photo" for e in self.events()), 1)

    def test_changed_setup_can_restart_and_missing_photo_has_a_role(self):
        bad = self.config()[:8]
        bad[-1] = str(self.root / "missing.jpg")
        report, code, stderr = self.cli(["yes", *bad])
        self.assertEqual(code, 1, stderr)
        self.assertEqual(report["missing"]["U4.a.photo"], "missing attachment")
        self.assertIn("Attachment U4.a.photo", stderr)
        fresh = self.config()
        fresh[2] = "Fresh wiring description"
        ready, code, stderr = self.cli(["restart", *fresh, *self.config(), "not built", "skipped"])
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.record(ready)["a"]["wiring"], "Fresh wiring description")

    def test_documented_stops_end_collection_before_the_next_reading(self):
        for value, reason in (("/wake", "Unexpected wake"), ("/fuse", "Meter fuse blown"),
                              ("/unsettled", "Reading never settles"), ("1.00001", "1.00001 mA"),
                              ("/high 1.2", "1.2 mA")):
            with self.subTest(value=value):
                self.directory = self.root / reason
                report, code, stderr = self.cli(["yes", *self.config(readings=(value,), steady=())])
                self.assertEqual(code, 3, stderr)
                self.assertIn(reason, report["stop_reason"])
                self.assertNotIn("Minute 2", stderr)
                self.assertNotIn("U4.b.transition", stderr)
                self.assertTrue(report["missing"])
                self.assertEqual(self.cli()[0], report)

    def test_final_configuration_high_range_keeps_validator_fail_and_stop(self):
        report, code, stderr = self.cli(["yes", *self.config(), *self.config(), "measured",
                                         *self.config(steady=("range", "0.2", "1.00000000000000001"))])
        self.assertEqual(code, 3, stderr)
        self.assertNotIn("U4.timer.choice", stderr)
        self.assertIn(b"c FAIL", (self.directory / report["packet"]).read_bytes())
        self.assertEqual(self.record(report)["c"]["steady_ma"][-1], Decimal("1.00000000000000001"))

    def test_resume_recovers_a_high_reading_committed_before_stop(self):
        with open_session(self.directory, unit="U4", mode="synthetic") as session:
            session.answer("a", "U4.a.window_1.readings_ma.1", "decimal", "2.1")
        report, code, stderr = self.cli()
        self.assertEqual(code, 3, stderr)
        self.assertIn("2.1 mA", report["stop_reason"])
        self.assertNotIn("Confirm the production", stderr)

    def test_attempt_paused_during_temporary_build_preserves_restore_through_stop(self):
        report, code, stderr = self.cli(["yes", *self.config(), *self.config(), "not built", "measure", "yes"])
        self.assertEqual(code, 1, stderr)
        self.assertIn("temporary 60 s build", stderr)
        self.assertEqual(report["restore"], "pending")
        self.assertEqual(report["missing"]["U4.timer.result"], "missing observation")
        self.assertEqual(self.cli([], "--stop")[1], 3)
        self.assertEqual(self.cli()[0]["restore"], "pending")
        stopped, code, stderr = self.cli(["yes", "yes"], "--restore", "confirmed")
        self.assertEqual(code, 3, stderr)
        self.assertEqual(stopped["restore"], "confirmed")
        self.assertNotIn("timer", self.record(stopped))
        self.assertEqual(stopped["missing"]["U4.timer.result"], "missing observation")

    def test_restoring_an_interrupted_timer_leaves_the_observation_open(self):
        self.cli(["yes", *self.config(), *self.config(), "not built", "measure", "yes", "yes", "yes",
                  "measured", "150", "/pause"])
        restored, code, stderr = self.cli(["yes", "yes"], "--restore", "confirmed")
        self.assertEqual(code, 1, stderr)
        self.assertEqual(restored["restore"], "confirmed")
        self.assertEqual(restored["missing"]["U4.timer.duration_s"], "missing answer")
        self.assertNotIn("timer", self.record(restored))
        ready, code, stderr = self.cli(["not measurable"])
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.record(ready)["timer"], "not measurable")

    def test_packet_alone_cannot_clear_missing_roles(self):
        with open_session(self.directory, unit="U4", mode="synthetic") as session:
            path = session.publish_json("fixture", "U4.record", "record.json", {**RECORD, "synthetic": True})
            session.run_packet("fixture", "U4.packet", path)
        report, code, stderr = self.cli([], "--pause")
        self.assertEqual(code, 1, stderr)
        self.assertEqual(report["packets"], {"U4.packet": 4})
        self.assertIn("U4.a.photo", report["missing"])
        self.assertIn("U4.setup.production", report["missing"])

    def test_recorder_child_is_the_offline_packet_tool(self):
        replies = iter(["yes", *self.config(), *self.config(), "not built", "measure", "yes", "yes", "yes",
                        "not measurable", "yes", "yes"])
        with open_session(self.directory, unit="U4", mode="synthetic") as session:
            with patch("session_recorder.subprocess.run", wraps=subprocess.run) as run:
                report = record_u4(session, ask=lambda _: next(replies), notice=lambda _: None)
            self.assertEqual(report["state"], "handoff ready")
            self.assertEqual(self.record(report)["timer"], "not measurable")
            run.assert_called_once()
            argv, = run.call_args.args
            self.assertEqual(argv, [sys.executable, "-IB", str(TOOLS / "u4_packet.py"), report["record"]])
            self.assertEqual(run.call_args.kwargs["env"]["PATH"], "/usr/bin:/bin")


if __name__ == "__main__":
    unittest.main()
