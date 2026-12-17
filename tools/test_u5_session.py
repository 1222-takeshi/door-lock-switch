"""Exercise the U5 session flow with scripted answers and synthetic samples only."""

from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import u5_session

TOOLS = Path(__file__).resolve().parent
SETUP = ["yes", "yes", "yes", "119800", "100100", "Synthetic DMM", "Synthetic supply"]


def points(name):
    rows = [row for row in (TOOLS / "samples" / name).read_text().splitlines() if not row.startswith("#")]
    return [value for row in rows[1:] for value in row.split(",")]


class Script:
    """Answer prompts in order; EOF after the last answer, like Ctrl-D."""

    def __init__(self, answers):
        self.answers, self.prompts, self.said = list(answers), [], []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)


class U5SessionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.directory = self.base / "run"
        self.photo = self.base / "wiring.jpg"
        self.photo.write_bytes(b"SYNTHETIC wiring photo fixture")

    def run_flow(self, answers, *, resume=False):
        script = Script(answers)
        with u5_session.core.open_session(self.directory, unit="U5", mode="synthetic", resume=resume,
                                          notice=script.said.append) as session:
            report = u5_session.record_u5(session, ask=script, notice=script.said.append)
        return report, script

    def cli(self, *args, answers=()):
        return subprocess.run([sys.executable, "-B", str(TOOLS / "session_recorder.py"), *args],
                              input="\n".join(answers) + "\n" if answers else "",
                              capture_output=True, text=True, timeout=60)

    def round1(self):
        return [*SETUP, str(self.photo), "1.00", "2.20", "yes", *points("u5_initial.csv")]

    def round2(self, name="u5_verify_pass.csv", cal="1.0638", ratio="2.20"):
        return ["yes", "yes", "yes", cal, ratio, "yes", *points(name)]

    def artifact(self, name):
        return next(self.directory.glob(f"synthetic-*-{name}"))

    def restore(self, state, *, expect=1):
        result = self.cli("--mode", "synthetic", "--resume", str(self.directory), "--restore", state)
        self.assertEqual(result.returncode, expect, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["restore"], state)
        return report

    def test_complete_synthetic_session_matches_direct_packet(self):
        with patch.object(subprocess, "run", wraps=subprocess.run) as child:
            report, script = self.run_flow([*self.round1(), *self.round2()])
        git, first, second, packet = child.call_args_list
        self.assertEqual(git.args[0], ["git", "-C", str(TOOLS.parent), "rev-parse", "--verify", "HEAD"])
        calc = ["sh", str(TOOLS / "bench.sh"), "u5-calc", "-"]
        self.assertEqual(first.args[0], [*calc, "--cal", "1.00", "--ratio", "2.20", "--rtop", "119800", "--rbot", "100100"])
        self.assertEqual(second.args[0], [*calc, "--verify", "--cal", "1.0638", "--ratio", "2.20"])
        self.assertEqual(packet.args[0][:3], [sys.executable, "-IB", str(TOOLS / "u5_packet.py")])
        for call in (first, second, packet):
            self.assertEqual(call.kwargs["env"], u5_session.core.OFFLINE_ENV)
            self.assertEqual(call.kwargs["cwd"], self.directory)
        self.assertEqual(script.answers, [])
        self.assertEqual((report["state"], report["restore"]), ("unfinished", "pending"))
        self.assertEqual(report["missing"], {"U5.flash_main_restored": "unconfirmed restore"})
        self.assertEqual(report["packets"], {"U5.packet": 4})
        self.assertIn("RESULT: PASS", "\n".join(map(str, script.said)))
        paths = [report[name] for name in ("meta", "round1_csv", "round2_csv")]
        saved = (self.directory / report["packet"]).read_text()
        meta = json.loads((self.directory / paths[0]).read_text())
        self.assertEqual((meta["synthetic"], meta["verify_adc_cal"], meta["r_top_ohm"]), (True, 1.0638, 119800))
        for csv_name, sample, rnd, prefix, call in zip(paths[1:], ["u5_initial.csv", "u5_verify_pass.csv"],
                                                       u5_session.ROUNDS, ["initial", "verify"], [first, second]):
            data = (self.directory / csv_name).read_bytes()
            rows = data.decode().splitlines()
            self.assertEqual(rows[:2], ["# SYNTHETIC session example, not a measurement.",
                                       "meter_pack_v,adc_pin_v,serial1,serial2,serial3"])
            self.assertEqual(len(rows[2:]), 6)
            self.assertEqual([v for row in rows[2:] for v in row.split(",")], points(sample))
            self.assertEqual(call.kwargs["input"], data)
            digest = hashlib.sha256(data).hexdigest()
            self.assertEqual(meta[f"{prefix}_csv_sha256"], digest)
            self.assertIn(f"input {csv_name} sha256 {digest}", (self.directory / report[f"{rnd}_calc"]).read_text())
        self.assertEqual(packet.args[0][3:], paths)
        direct = subprocess.run([sys.executable, "-IB", str(TOOLS / "u5_packet.py"), *paths], cwd=self.directory,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual((direct.returncode, direct.stdout), (4, saved))
        ready = self.restore("confirmed", expect=0)
        self.assertEqual((ready["state"], ready["missing"], ready["packet"], ready["packets"]),
                         ("handoff ready", {}, report["packet"], {"U5.packet": 4}))

    def test_unconfirmed_gate_pauses_before_any_measurement_and_is_asked_again(self):
        report, script = self.run_flow(["yes", "no", "119800"])
        self.assertEqual(len(script.prompts), 2)
        self.assertEqual(script.answers, ["119800"])
        self.assertTrue(report["paused"])
        self.assertEqual(report["missing"]["U5.setup.ground"], "unconfirmed gate")
        report, script = self.run_flow(["yes", "/stop"], resume=True)
        self.assertEqual(len(script.prompts), 2)
        self.assertEqual(report["state"], "stopped")
        report, script = self.run_flow([], resume=True)
        self.assertEqual((script.prompts, report["state"]), ([], "stopped"))

    def test_resume_reconfirms_gates_and_repeats_only_the_interrupted_point(self):
        partial = self.round1()[:-30] + points("u5_initial.csv")[:7] + ["/pause"]
        report, _ = self.run_flow(partial)
        self.assertTrue(report["paused"])
        self.assertEqual(report["missing"]["U5.round1.point_4.5"], "missing answer")
        self.assertNotIn("U5.round1.point_4.0", report["missing"])
        self.restore("confirmed")
        report, script = self.run_flow(["yes"] * 4 + points("u5_initial.csv")[5:] + ["yes", "no"], resume=True)
        self.assertEqual(len([p for p in script.prompts if "?" in p]), 6)
        self.assertTrue(script.prompts[4].startswith("round1 4.5 V: pack input V"))
        self.assertEqual(report["restore"], "pending")
        self.assertIn("U5.round2.point_4.0", report["missing"])
        self.assertIn("U5.round2.ground", report["missing"])
        self.assertNotIn("U5.round1.csv", report["missing"])

    def test_pin_voltage_stop_precedes_serial_prompts(self):
        values = points("u5_initial.csv")
        report, script = self.run_flow([*self.round1()[:-30], "abc", "-1", values[0], "3.3001", "unused"])
        self.assertIn("Expected decimal. Try again.", script.said)
        self.assertIn("Expected a positive number. Try again.", script.said)
        self.assertEqual(report["state"], "stopped")
        self.assertEqual(script.answers, ["unused"])
        self.assertEqual(report["missing"]["U5.round1.point_4.0"], "missing answer")
        report, script = self.run_flow([], resume=True)
        self.assertEqual((script.prompts, report["state"], report["restore"]), ([], "stopped", "pending"))

    def test_blank_serial_pauses_but_observed_absence_stops(self):
        start = [*self.round1()[:-30], "4.00", "3.3"]
        report, script = self.run_flow([*start, "", "unused"])
        self.assertTrue(report["paused"])
        self.assertEqual(report["missing"]["U5.round1.point_4.0"], "missing answer")
        self.assertEqual(script.answers, ["unused"])
        report, script = self.run_flow(["yes"] * 4 + ["4.00", "3.3", "none", "unused"], resume=True)
        self.assertEqual(report["state"], "stopped")
        self.assertEqual(script.answers, ["unused"])
        self.assertTrue(any(line.startswith("STOP: no [u5] lines") for line in script.said))

    def test_missing_setup_or_build_pauses_before_points(self):
        report, script = self.run_flow([*SETUP[:3], "", "unused"])
        self.assertTrue(report["paused"])
        self.assertEqual(report["restore"], "not_required")
        self.assertIn("U5.setup.r_top_ohm", report["missing"])
        self.assertEqual(script.answers, ["unused"])
        report, script = self.run_flow([*SETUP, str(self.photo), "1.00", "", "unused"], resume=True)
        self.assertTrue(report["paused"])
        self.assertEqual(report["restore"], "pending")
        self.assertIn("U5.round1.divider_ratio", report["missing"])
        self.assertEqual(script.answers, ["unused"])

    def test_wrong_pair_pauses_then_accepts_measured_ratio_pair(self):
        verify = self.round2(cal="1.0638", ratio="2.1968")
        report, script = self.run_flow([*self.round1(), *verify])
        self.assertTrue(report["paused"])
        self.assertEqual(script.answers, verify[5:])
        self.assertIn("U5.round2.build", report["missing"])
        report, script = self.run_flow(self.round2(cal="1.0654", ratio="2.1968"), resume=True)
        self.assertEqual(report["missing"], {"U5.flash_main_restored": "unconfirmed restore"})
        self.assertEqual(report["packets"], {"U5.packet": 4})
        self.assertEqual(script.answers, [])

    def test_round2_rechecks_physical_gates_before_resuming_points(self):
        verify = self.round2()
        report, _ = self.run_flow([*self.round1(), *verify[:12], "/pause"])
        self.assertTrue(report["paused"])
        report, script = self.run_flow(["yes", "yes", "no", "unused"], resume=True)
        self.assertTrue(report["paused"])
        self.assertEqual(script.answers, ["unused"])
        self.assertIn("U5.round2.power", report["missing"])
        self.assertNotIn("U5.round2.point_4.0", report["missing"])
        report, script = self.run_flow(["yes"] * 4 + verify[11:], resume=True)
        self.assertTrue(script.prompts[4].startswith("round2 4.5 V: pack input V"))
        self.assertEqual(report["packets"], {"U5.packet": 4})

    def test_completed_resume_preserves_confirmed_restore_and_allows_missing_photo(self):
        first = self.round1()
        first[7] = ""
        report, _ = self.run_flow([*first, *self.round2()])
        self.assertEqual(report["packets"], {})
        self.assertEqual(report["missing"], {"U5.setup.wiring_photo": "missing attachment", "U5.meta": "missing output",
                                            "U5.packet": "missing output", "U5.flash_main_restored": "unconfirmed restore"})
        self.restore("confirmed")
        report, script = self.run_flow([str(self.photo)], resume=True)
        self.assertEqual(len(script.prompts), 1)
        self.assertIn("wiring photo", script.prompts[0])
        self.assertEqual(report["missing"], {})
        self.assertEqual(report["packets"], {"U5.packet": 4})
        self.assertEqual(report["state"], "handoff ready")
        report, script = self.run_flow([], resume=True)
        self.assertEqual((script.prompts, report["restore"]), ([], "confirmed"))

    def test_precise_decimals_remain_numbers_in_metadata(self):
        first = self.round1()
        first[3] = "119800.000000000000001"
        report, _ = self.run_flow([*first, *self.round2()])
        meta = json.loads(self.artifact("meta.json").read_text(), parse_float=Decimal)
        self.assertEqual(meta["r_top_ohm"], Decimal(first[3]))
        self.assertEqual(report["packets"], {"U5.packet": 4})

    def test_resume_after_round2_csv_publish_interruption_is_offline(self):
        publish = u5_session.core.Session.publish

        def interrupt(session, step, role, name, data):
            if role == "U5.round2.csv":
                (session.directory / "synthetic-unpublished-round2.csv").write_bytes(data)
                raise KeyboardInterrupt
            return publish(session, step, role, name, data)

        with patch.object(u5_session.core.Session, "publish", new=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_flow([*self.round1(), *self.round2()])
        self.restore("confirmed")
        report, script = self.run_flow([], resume=True)
        self.assertEqual((script.prompts, report["restore"], report["missing"]), ([], "confirmed", {}))
        self.assertEqual(report["unpublished"], ["synthetic-unpublished-round2.csv"])
        self.assertEqual(report["packets"], {"U5.packet": 4})

    def test_pin_stop_observation_survives_interruption_before_stop_event(self):
        with patch.object(u5_session.core.Session, "stop", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_flow([*self.round1()[:-30], "4.00", "3.4"])
        report, script = self.run_flow([], resume=True)
        self.assertEqual((script.prompts, report["state"], report["restore"]), ([], "stopped", "pending"))

    def test_raw_candidate_exit_four_stops_even_if_stop_event_was_interrupted(self):
        with u5_session.core.open_session(self.directory, unit="U5", mode="synthetic") as session:
            session.restore("round1", "pending")
            for key, value in zip((key for key, _ in u5_session.SETUP), SETUP[3:]):
                session.answer("setup", f"U5.setup.{key}", "decimal" if key.endswith("ohm") else "text", value)
            session.answer("round1", "U5.round1.adc_cal", "decimal", "1.00")
            session.answer("round1", "U5.round1.divider_ratio", "decimal", "2.20")
            data = (TOOLS / "samples/u5_initial.csv").read_bytes().replace(b"6.60,3.000", b"6.60,3.400")
            session.publish("round1", "U5.round1.csv", "round1.csv", data)
        with patch.object(u5_session.core.Session, "stop", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_flow([], resume=True)
        self.assertTrue(self.artifact("round1-calc.txt").read_text().startswith("u5-calc exit 4\n"))
        report, script = self.run_flow([], resume=True)
        self.assertEqual((script.prompts, report["state"], report["packets"]), ([], "stopped", {}))
        self.assertIn("U5.round2.csv", report["missing"])

    def test_identical_rounds_get_packet_invalid_exit(self):
        sample = "u5_verify_pass.csv"
        first = [*self.round1()[:-30], *points(sample)]
        report, _ = self.run_flow([*first, *self.round2(sample, cal="1.0020")])
        self.assertEqual(report["packets"], {"U5.packet": 2})
        self.assertIn("same file contents", self.artifact("packet.txt").read_text())
        restored = self.restore("confirmed")
        self.assertEqual((restored["state"], restored["packets"]), ("unfinished", {"U5.packet": 2}))

    def test_verification_fail_stops_and_keeps_both_rounds_and_packet(self):
        report, script = self.run_flow([*self.round1(), *self.round2("u5_verify_fail.csv")])
        self.assertEqual(report["state"], "stopped")
        self.assertIn("RESULT: FAIL", "\n".join(map(str, script.said)))
        self.assertEqual(report["packets"], {"U5.packet": 4})
        self.assertEqual(report["missing"], {"U5.flash_main_restored": "unconfirmed restore"})
        self.assertTrue(self.artifact("round2-calc.txt").read_text().startswith("u5-calc exit 3\n"))
        self.restore("unknown", expect=3)
        report, script = self.run_flow([], resume=True)
        self.assertEqual((script.prompts, report["state"], report["restore"]), ([], "stopped", "unknown"))
        self.restore("confirmed", expect=3)
        report, script = self.run_flow([], resume=True)
        self.assertEqual((script.prompts, report["state"], report["restore"]), ([], "stopped", "confirmed"))

    def test_cli_pauses_on_eof_and_refuses_another_mode(self):
        first = self.cli("--unit", "U5", "--mode", "synthetic", "--run-dir", str(self.directory), answers=("yes",))
        self.assertEqual(first.returncode, 1, first.stderr)
        self.assertTrue(json.loads(first.stdout)["paused"])
        self.assertIn("GND is shared", first.stderr)
        other = self.cli("--mode", "real", "--resume", str(self.directory))
        self.assertEqual(other.returncode, 2)
        self.assertIn("mode", other.stderr)

    def test_cli_pause_and_stop_preserve_pending_restore(self):
        first = self.cli("--unit", "U5", "--mode", "synthetic", "--run-dir", str(self.directory),
                         answers=self.round1()[:-30])
        self.assertEqual(first.returncode, 1, first.stderr)
        self.assertEqual(json.loads(first.stdout)["restore"], "pending")
        for action, code in (("--pause", 1), ("--stop", 3), (None, 3)):
            options = (action,) if action else ()
            result = self.cli("--mode", "synthetic", "--resume", str(self.directory), *options)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertEqual(json.loads(result.stdout)["restore"], "pending")
            self.assertNotIn("GND is shared", result.stderr)


if __name__ == "__main__":
    unittest.main()
