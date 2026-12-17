"""Exercise the U6 session flow with scripted answers and synthetic fixtures only."""

from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import u6_session

TOOLS = Path(__file__).resolve().parent
ENV = {**os.environ, "PATH": "/usr/bin:/bin"}
GATES = ["yes"] * len(u6_session.PREREQ_GATES)
SETUP = ["2026-12-17 synthetic operator", "9 g servo (owned)", "disc horn, centre screw", "2", "OK synthetic rig"]
TUNING = ["lower", "13", "13", "0.8", "0.7", "300", "200"]
FINAL = ["yes", "no", "separate 5 V", "no"]
TRIAL = ["20", "20", "0"]


class Script:
    def __init__(self, answers):
        self.answers, self.prompts, self.said = list(answers), [], []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)


class U6SessionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.directory = self.base / "run"
        self.fixtures = {}
        for name, data in (("rig.jpg", b"rig photo fixture"), ("clearance.jpg", b"clearance photo fixture"),
                           ("scale.jpg", b"scale photo fixture"), ("cycles.mp4", b"20 cycle video fixture"),
                           ("press.log", b"[boot] synthetic press fixture")):
            path = self.base / name
            path.write_bytes(data)
            self.fixtures[name] = str(path)
        self.attachments = [self.fixtures[name] for name in
                            ("rig.jpg", "clearance.jpg", "scale.jpg", "cycles.mp4", "press.log")]

    def complete_answers(self, *, direction="lower", swing=("13", "13"), clearance=("0.8", "0.7"),
                          scale=("300", "200"), manual="yes", drag="no",
                          supply="separate 5 V", reset="no", trial=("20", "20", "0"),
                          attachments=None):
        return [*GATES, *SETUP, direction, *swing, *clearance, *scale,
                manual, drag, supply, reset, *trial,
                *(self.attachments if attachments is None else attachments)]

    def run_flow(self, answers, *, resume=False, restore=None):
        script = Script(answers)
        with u6_session.core.open_session(self.directory, unit="U6", mode="synthetic", resume=resume,
                                          notice=script.said.append) as session:
            report = u6_session.record_u6(session, ask=script, notice=script.said.append, restore=restore)
        return report, script

    def cli(self, *args, answers=(), resume=None):
        if resume is None:
            resume = self.directory.exists()
        location = ["--resume", str(self.directory)] if resume else ["--unit", "U6", "--run-dir", str(self.directory)]
        return subprocess.run([sys.executable, "-B", str(TOOLS / "session_recorder.py"),
                               "--mode", "synthetic", *location, *args],
                              env=ENV, input="\n".join(answers) + "\n" if answers else "",
                              capture_output=True, text=True, timeout=30)

    def artifact(self, role, event=None):
        for path, item in self.events_files():
            if item["role"] == role and (event is None or item["event"] == event):
                return path
        self.fail(f"missing {role}")

    def events_files(self):
        rows = [json.loads(line) for line in (self.directory / "journal.jsonl").read_text().splitlines()]
        return [(row["path"], row) for row in rows if row.get("event") in ("attachment", "output", "packet")]

    def events(self):
        return [json.loads(line) for line in (self.directory / "journal.jsonl").read_text().splitlines()]

    def test_complete_synthetic_matches_direct_packet(self):
        with patch.object(subprocess, "run", wraps=subprocess.run) as child:
            report, script = self.run_flow(self.complete_answers())
        self.assertEqual(script.answers, [])
        calls = [call.args[0] for call in child.call_args_list]
        packet_args = [argv for argv in calls if len(argv) > 2 and str(argv[2]).endswith("u6_packet.py")]
        self.assertEqual(len(packet_args), 1)
        self.assertEqual(packet_args[0][:3], [sys.executable, "-IB", str(TOOLS / "u6_packet.py")])
        for argv in calls:
            self.assertTrue(argv[0] == "git" or argv[:3] == [sys.executable, "-IB", str(TOOLS / "u6_packet.py")], argv)
        packet_call = next(call for call in child.call_args_list if call.args[0][0] == sys.executable)
        self.assertEqual(packet_call.kwargs["env"], u6_session.core.OFFLINE_ENV)
        self.assertEqual(packet_call.kwargs["cwd"], self.directory)
        self.assertEqual(packet_call.kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual((report["state"], report["restore"]), ("unfinished", "pending"))
        self.assertEqual(report["missing"], {"U6.flash_main_restored": "unconfirmed restore"})
        self.assertEqual(report["packets"], {"U6.packet": 4})
        self.assertIn("AUTO-CYCLES", "\n".join(map(str, script.said)))
        self.assertIn("5.5 N is not a target", "\n".join(map(str, script.said)))
        record_path = report["record"]
        meta_path = report["meta"]
        packet_path = report["packet"]
        self.assertEqual(packet_call.args[0][3:], [meta_path, record_path])
        record = json.loads((self.directory / record_path).read_bytes(), parse_float=Decimal)
        self.assertIs(record["synthetic"], True)
        self.assertEqual((record["direction_a"], record["upper_press_sign"]), ("lower", -1))
        self.assertEqual(record["swing_deg"], [Decimal("13"), Decimal("13")])
        self.assertEqual(record["clearance_mm"], [Decimal("0.8"), Decimal("0.7")])
        self.assertEqual(record["scale_g"], [Decimal("300"), Decimal("200")])
        self.assertEqual(record["force_n"], [Decimal("300") * Decimal("0.00981"),
                                             Decimal("200") * Decimal("0.00981")])
        self.assertEqual((record["trials"], record["toggles_ok"], record["double_toggles"]), (20, 20, 0))
        self.assertEqual((record["manual_ok"], record["pad_drag"], record["reset_seen"]), (True, False, False))
        self.assertEqual(record["supply"], "separate 5 V")
        self.assertEqual(record["boot_log"], self.artifact("U6.press_boot_log"))
        self.assertEqual(record["setup"]["felt_mm"], Decimal("2"))
        meta = json.loads((self.directory / meta_path).read_text())
        self.assertEqual(meta, {"synthetic": True, "photo": self.artifact("U6.rig_photo"),
                                "video": self.artifact("U6.video")})
        for name in ("rig.jpg", "clearance.jpg", "scale.jpg", "cycles.mp4", "press.log"):
            saved = self.artifact({**{"rig.jpg": "U6.rig_photo", "clearance.jpg": "U6.clearance_photo",
                                      "scale.jpg": "U6.scale_photo", "cycles.mp4": "U6.video",
                                      "press.log": "U6.press_boot_log"}}[name])
            self.assertEqual((self.directory / saved).read_bytes(), Path(self.fixtures[name]).read_bytes())
        saved_packet = (self.directory / packet_path).read_text()
        self.assertIn("Outcome: SYNTHETIC example. No physical result is established.", saved_packet)
        self.assertIn("PASS: recorded U6 bench criteria", saved_packet)
        self.assertIn("measured 2.943", saved_packet)
        direct = subprocess.run([sys.executable, "-IB", str(TOOLS / "u6_packet.py"), meta_path, record_path],
                                cwd=self.directory, env=ENV, capture_output=True, text=True, timeout=30)
        self.assertEqual((direct.returncode, direct.stdout), (4, saved_packet))
        pending = next(e["seq"] for e in self.events() if e["event"] == "restore" and e["state"] == "pending")
        direction = next(e["seq"] for e in self.events() if e.get("role") == "U6.direction_a")
        self.assertLess(pending, direction)
        ready, script = self.run_flow([], resume=True, restore="confirmed")
        self.assertEqual(script.prompts, [])
        self.assertEqual((ready["state"], ready["restore"], ready["missing"]), ("handoff ready", "confirmed", {}))
        self.assertEqual(ready["packets"], {"U6.packet": 4})
        self.assertNotIn("5.5 N is not a target", (self.directory / record_path).read_text())
        run_cli = self.cli("--restore", "confirmed")
        self.assertEqual(run_cli.returncode, 0, run_cli.stderr)
        self.assertEqual(json.loads(run_cli.stdout)["state"], "handoff ready")

    def test_upper_direction_and_zero_force_are_recorded(self):
        report, script = self.run_flow(self.complete_answers(direction="upper", scale=("0", "0")))
        record = json.loads((self.directory / report["record"]).read_bytes(), parse_float=Decimal)
        self.assertEqual((record["direction_a"], record["upper_press_sign"]), ("upper", 1))
        self.assertEqual(record["scale_g"], [Decimal("0"), Decimal("0")])
        self.assertEqual(record["force_n"], [Decimal("0"), Decimal("0")])
        self.assertEqual(report["packets"], {"U6.packet": 4})
        self.assertEqual(script.answers, [])

    def test_missing_video_and_press_log_block_handoff_until_attached(self):
        attachments = [self.attachments[0], self.attachments[1], self.attachments[2], "", ""]
        report, script = self.run_flow(self.complete_answers(attachments=attachments))
        self.assertEqual(script.answers, [])
        self.assertIn("U6.video", report["missing"])
        self.assertIn("U6.press_boot_log", report["missing"])
        self.assertIn("U6.record", report["missing"])
        self.assertIn("U6.meta", report["missing"])
        self.assertIn("U6.packet", report["missing"])
        self.assertEqual(report["packets"], {})
        restored, _ = self.run_flow([], resume=True, restore="confirmed")
        self.assertEqual(restored["state"], "unfinished")
        self.assertEqual(restored["restore"], "confirmed")
        self.assertIn("U6.video", restored["missing"])
        ready, script = self.run_flow([self.fixtures["cycles.mp4"], self.fixtures["press.log"]], resume=True)
        self.assertEqual(script.prompts, [p for p in script.prompts if "path" in p])
        self.assertEqual(ready["state"], "handoff ready")
        self.assertEqual(ready["missing"], {})
        self.assertEqual(ready["packets"], {"U6.packet": 4})
        self.assertEqual(len([e for e in self.events() if e.get("role") == "U6.video"]), 1)

    def test_prerequisite_gate_refusal_blocks_pending_and_prompting(self):
        for index, (key, _) in enumerate(u6_session.PREREQ_GATES):
            with self.subTest(gate=key):
                self.directory = self.base / f"gate-{index}"
                report, script = self.run_flow([*["yes"] * index, "no", "unused"])
                self.assertTrue(report["paused"])
                self.assertEqual(report["restore"], "not_required")
                self.assertEqual(report["missing"][f"U6.setup.{key}"], "unconfirmed gate")
                self.assertEqual(script.answers, ["unused"])
                self.assertFalse(any(e["event"] == "restore" for e in self.events()))

    def test_interrupted_input_resumes_after_gate_reconfirmation(self):
        partial = [*GATES, *SETUP[:3], "/pause"]
        report, script = self.run_flow(partial)
        self.assertTrue(report["paused"])
        self.assertEqual(report["restore"], "pending")
        self.assertIn("U6.setup.felt_mm", report["missing"])
        self.assertNotIn("U6.setup.date_operator", report["missing"])
        remainder = [*SETUP[3:], "upper", "13", "13", "0.8", "0.7", "300", "200",
                     "yes", "no", "separate 5 V", "no", *TRIAL, *self.attachments]
        report, script = self.run_flow([*GATES, *remainder], resume=True)
        self.assertEqual(script.prompts[:len(GATES)][0].startswith("U6.setup.printed_a"), True)
        self.assertFalse(any("date_operator" in p for p in script.prompts))
        self.assertEqual(report["missing"], {"U6.flash_main_restored": "unconfirmed restore"})
        self.assertEqual(report["packets"], {"U6.packet": 4})
        record = json.loads((self.directory / report["record"]).read_bytes(), parse_float=Decimal)
        self.assertEqual(record["setup"]["horn"], SETUP[2])
        self.assertEqual(record["direction_a"], "upper")

    def test_interrupted_consecutive_trial_restarts_as_whole(self):
        partial = [*GATES, *SETUP, "lower", "13", "13", "0.8", "0.7", "300", "200",
                   "yes", "no", "separate 5 V", "no", "19", "/pause"]
        report, script = self.run_flow(partial)
        self.assertTrue(report["paused"])
        self.assertEqual(report["restore"], "pending")
        self.assertIn("U6.trial.toggles_ok", report["missing"])
        self.assertNotIn("U6.trial.trials", report["missing"])
        resume = [*GATES, "20", "20", "0", *self.attachments]
        report, script = self.run_flow(resume, resume=True)
        self.assertEqual(len([p for p in script.prompts if "Cycles observed" in p]), 1)
        self.assertEqual(len([p for p in script.prompts if "Successful single toggles" in p]), 1)
        self.assertEqual(len([p for p in script.prompts if "Double toggles" in p]), 1)
        self.assertIn("interrupted consecutive trial restarts as a whole", "\n".join(map(str, script.said)))
        record = json.loads((self.directory / report["record"]).read_bytes(), parse_float=Decimal)
        self.assertEqual((record["trials"], record["toggles_ok"], record["double_toggles"]), (20, 20, 0))
        answers = {e.get("role"): e.get("value") for e in self.events() if e["event"] == "answer"}
        self.assertEqual(answers["U6.trial.trials"], 19)
        self.assertEqual(answers["U6.trial.take"], 1)
        self.assertEqual(answers["U6.trial.take_1.trials"], 20)
        self.assertEqual(report["missing"], {"U6.flash_main_restored": "unconfirmed restore"})

    def test_reset_and_drag_stops_keep_incomplete_restore_and_stop_after_restore(self):
        prefix = [*GATES, *SETUP, "lower", "13", "13", "0.8", "0.7", "300", "200", "yes"]
        for value, missing in (("yes", "U6.supply"),):
            self.directory = self.base / "drag-stop"
            report, script = self.run_flow([*prefix, value, "unused"])
            self.assertEqual((report["state"], report["paused"], report["restore"]), ("stopped", False, "pending"))
            self.assertEqual(script.answers, ["unused"])
            self.assertIn("pad drag", report["stop_reason"].lower())
            self.assertIn(missing, report["missing"])
            self.assertIn("U6.trial.trials", report["missing"])
            self.assertNotIn("U6.record", report)
            self.assertEqual(report["packets"], {})
        self.directory = self.base / "reset-stop"
        report, script = self.run_flow([*GATES, *SETUP, "lower", "13", "13", "0.8", "0.7", "300", "200",
                                        "yes", "no", "separate 5 V", "yes", "unused"])
        self.assertEqual((report["state"], report["restore"]), ("stopped", "pending"))
        self.assertEqual(script.answers, ["unused"])
        self.assertIn("reset or brown-out", report["stop_reason"].lower())
        self.assertIn("separate 5 V", report["stop_reason"])
        self.assertIn("U6.trial.trials", report["missing"])
        self.assertEqual(report["packets"], {})
        stopped_resume, script = self.run_flow([], resume=True)
        self.assertEqual((script.prompts, stopped_resume["state"], stopped_resume["restore"]),
                         ([], "stopped", "pending"))
        restored, script = self.run_flow([], resume=True, restore="confirmed")
        self.assertEqual((script.prompts, restored["state"], restored["restore"]),
                         ([], "stopped", "confirmed"))
        cli = self.cli("--restore", "confirmed")
        self.assertEqual(cli.returncode, 3, cli.stderr)
        self.assertEqual(json.loads(cli.stdout)["state"], "stopped")

    def test_interrupted_stop_event_is_recovered(self):
        prefix = [*GATES, *SETUP, "lower", "13", "13", "0.8", "0.7", "300", "200",
                  "yes", "no", "separate 5 V", "yes"]
        with patch.object(u6_session.core.Session, "stop", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_flow(prefix)
        report, script = self.run_flow([], resume=True)
        self.assertEqual((script.prompts, report["state"], report["restore"]), ([], "stopped", "pending"))
        self.assertIn("reset or brown-out", report["stop_reason"].lower())

    def test_documented_fault_tokens_stop_collection(self):
        for token, fragment in (("/heat", "hot"), ("/buzz", "stall"), ("/stall", "stall"),
                                ("/binding", "binding"), ("/contact", "touching"),
                                ("/drag", "drag"), ("/motion", "unexpected"), ("/reset", "reset")):
            with self.subTest(token=token):
                self.directory = self.base / f"fault-{token[1:]}"
                report, script = self.run_flow([*GATES, "/stop" if token == "/stop" else token, "unused"])
                self.assertEqual((report["state"], report["restore"], script.answers), ("stopped", "pending", ["unused"]))
                self.assertIn(fragment, report["stop_reason"].lower())
                self.assertIn("U6.setup.date_operator", report["missing"])

    def test_complete_invalid_records_keep_validator_diagnostics(self):
        cases = (
            (dict(trial=("19", "19", "0")), 2, "INCOMPLETE: trials"),
            (dict(trial=("20", "19", "0")), 3, "FAIL: 19/20 single-toggle trials"),
            (dict(trial=("20", "19", "1")), 3, "FAIL: 1 double toggle"),
            (dict(clearance=("0", "-0.1")), 3, "FAIL: rest clearance must be positive"),
            (dict(manual="no"), 3, "FAIL: manual operation obstructed at rest"),
        )
        for index, (changes, code, diagnostic) in enumerate(cases):
            with self.subTest(changes=changes):
                self.directory = self.base / f"invalid-{index}"
                report, script = self.run_flow(self.complete_answers(**changes))
                self.assertEqual(script.answers, [])
                if code == 3:
                    self.assertEqual(report["packets"], {"U6.packet": 4})
                else:
                    self.assertEqual(report["packets"], {"U6.packet": 4})
                saved = (self.directory / report["packet"]).read_text()
                self.assertIn(diagnostic, saved)
                self.assertEqual(report["restore"], "pending")
                self.assertEqual(report["state"], "unfinished")
                self.assertIn("U6.flash_main_restored", report["missing"])

    def test_recorded_fail_hands_off_but_invalid_record_does_not(self):
        for index, (changes, ready, exit_code) in enumerate((
                (dict(trial=("20", "19", "0")), "handoff ready", 3),
                (dict(trial=("19", "19", "0")), "unfinished", 2))):
            with self.subTest(changes=changes):
                self.directory = self.base / f"verdict-{index}"
                self.run_flow(self.complete_answers(**changes))
                report, _ = self.run_flow([], resume=True, restore="confirmed")
                self.assertEqual(report["validator_exit"], exit_code)
                self.assertEqual(report["state"], ready)
                self.assertEqual(report["packets"], {"U6.packet": 4})

    def test_early_fault_keeps_restore_pending(self):
        report, _ = self.run_flow(["yes", "/heat"])
        self.assertEqual((report["state"], report["restore"]), ("stopped", "pending"))
        self.assertIn("U6.flash_main_restored", report["missing"])
        report, _ = self.run_flow([], resume=True)
        self.assertEqual(report["restore"], "pending")

    def test_packet_alone_cannot_clear_missing_roles(self):
        record = dict(direction_a="upper", upper_press_sign=1, swing_deg=[13, 13], trials=20,
                      toggles_ok=20, double_toggles=0, manual_ok=True, pad_drag=False,
                      clearance_mm=[0.8, 0.7], force_n=[3.2, 3], supply="separate 5 V",
                      reset_seen=False, boot_log_captured=True, boot_log="press.txt")
        with u6_session.core.open_session(self.directory, unit="U6", mode="synthetic") as session:
            meta = session.publish_json("fixture", "U6.meta", "meta.json", {"synthetic": True})
            saved = session.publish_json("fixture", "U6.record", "record.json", record)
            session.run_packet("fixture", "U6.packet", meta, saved)
        report, script = self.run_flow([], resume=True)
        self.assertTrue(report["paused"])
        self.assertEqual(report["packets"], {"U6.packet": 4})
        self.assertIn("U6.press_boot_log", report["missing"])
        self.assertIn("U6.setup.printed_a", report["missing"])
        self.assertIn("U6.trial.trials", report["missing"])
        self.assertNotEqual(report["state"], "handoff ready")

    def test_resume_after_publication_interruption_rebuilds_with_fresh_name(self):
        publish = u6_session.core.Session.publish

        def interrupt(session, step, role, name, data):
            if role == "U6.record":
                (session.directory / "synthetic-unpublished-record.json").write_bytes(data)
                raise KeyboardInterrupt
            return publish(session, step, role, name, data)

        with patch.object(u6_session.core.Session, "publish", new=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_flow(self.complete_answers())
        report, script = self.run_flow([], resume=True, restore="confirmed")
        self.assertEqual(script.prompts, [])
        self.assertEqual(report["restore"], "confirmed")
        self.assertEqual(report["unpublished"], ["synthetic-unpublished-record.json"])
        self.assertEqual(report["missing"], {})
        self.assertEqual(report["packets"], {"U6.packet": 4})
        self.assertNotEqual(report["record"], "synthetic-unpublished-record.json")
        self.assertIn(b"SYNTHETIC example", (self.directory / report["packet"]).read_bytes())

    def test_cli_pauses_on_eof_refuses_wrong_mode_and_preserves_pending_restore(self):
        first = self.cli(answers=[*GATES, *SETUP[:2]])
        self.assertEqual(first.returncode, 1, first.stderr)
        self.assertTrue(json.loads(first.stdout)["paused"])
        self.assertEqual(json.loads(first.stdout)["restore"], "pending")
        self.assertIn("AUTO-CYCLES", first.stderr)
        other = subprocess.run([sys.executable, "-B", str(TOOLS / "session_recorder.py"),
                                "--mode", "real", "--resume", str(self.directory)],
                               env=ENV, capture_output=True, text=True, timeout=30)
        self.assertEqual(other.returncode, 2)
        self.assertIn("mode", other.stderr)
        for action, code in (("--pause", 1), ("--stop", 3), (None, 3)):
            options = (action,) if action else ()
            result = self.cli(*options, resume=True)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertEqual(json.loads(result.stdout)["restore"], "pending")
            self.assertNotIn("Confirm the physical setup", result.stderr)
        for state in ("pending", "unknown", "confirmed"):
            result = self.cli("--restore", state, resume=True)
            self.assertEqual(result.returncode, 3, result.stderr)
            self.assertEqual(json.loads(result.stdout)["restore"], state)


if __name__ == "__main__":
    unittest.main()
