"""Independent audit probes for the U4, U5 and U6 recorders (issue #204).

Scripted answers, synthetic fixtures and the real offline validators only.
Each scenario drives the flows through their public entry points and checks
the saved state, the validators' verdicts and the exit codes.
"""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from session_recorder import open_session, parse_answer
import u4_session
import u5_session
import u6_session
from test_u5_session import points

TOOLS = Path(__file__).resolve().parent
ENV = {**os.environ, "PATH": "/usr/bin:/bin"}
OFFLINE = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
POINT_NAMES = ("4.0", "4.5", "5.0", "5.5", "6.0", "6.6")
YES_NO = "(yes, no, /pause, /stop)"


class Responder:
    """Answer prompts by role or label; EOF after limit answers, like Ctrl-D."""

    def __init__(self, limit=10**6):
        self.limit, self.count, self.prompts = limit, 0, []

    def answer(self, prompt):
        raise NotImplementedError

    def __call__(self, prompt):
        if self.count >= self.limit:
            raise EOFError
        self.count += 1
        self.prompts.append(prompt)
        return self.answer(prompt)


class U6Responder(Responder):
    def __init__(self, files, limit=10**6, **overrides):
        super().__init__(limit)
        self.values = {
            "U6.direction_a": "lower", "U6.swing_deg.upper": "13", "U6.swing_deg.lower": "13",
            "U6.clearance_mm.upper": "0.8", "U6.clearance_mm.lower": "0.7",
            "U6.scale_g.upper": "300", "U6.scale_g.lower": "200", "U6.manual_ok": "yes",
            "U6.pad_drag": "no", "U6.supply": "separate 5 V", "U6.reset_seen": "no",
            "U6.setup.date_operator": "date", "U6.setup.servo": "servo", "U6.setup.horn": "horn",
            "U6.setup.felt_mm": "2", "U6.setup.layout": "OK", **files, **overrides}

    def answer(self, prompt):
        role = prompt.split(" · ")[0]
        if role in self.values:
            return self.values[role]
        if role.endswith((".trials", ".toggles_ok")):
            return "20"
        return "0" if role.endswith(".double_toggles") else "yes"


class U4Responder(Responder):
    def __init__(self, photo, limit=10**6, not_built=False):
        super().__init__(limit)
        self.photo, self.not_built = photo, not_built

    def answer(self, prompt):
        if prompt.startswith("Restore"):
            return "yes"
        role = prompt.split(" · ")[0]
        last = role.rsplit(".", 1)[-1]
        fixed = {"U4.c.choice": "not built" if self.not_built else "measured",
                 "U4.timer.choice": "skipped" if self.not_built else "measure",
                 "U4.timer.observation": "measured", "peak_ma": "120", "duration_s": "0.5",
                 "steady_type": "steady", "steady_ma": "0.2", "supply_v": "5"}
        if last == "photo":
            return self.photo
        if "readings_ma" in role:
            return "0.2"
        return fixed.get(role) or fixed.get(last) or (f"{last} text" if last in (
            "wiring", "supply_path", "meter", "meter_range") else "marked" if last in ("led", "ldo") else "yes")


class U5Responder(Responder):
    def __init__(self, photo, limit=10**6, **overrides):
        super().__init__(limit)
        self.photo, self.overrides = photo, overrides
        self.points = {"round1": points("u5_initial.csv"), "round2": points("u5_verify_pass.csv")}

    def answer(self, prompt):
        if prompt.rstrip().endswith(YES_NO):
            return "yes"
        for key, value in self.overrides.items():
            if key in prompt:
                return value
        match = re.match(r"(round\d) (\d\.\d) V: (.*)", prompt)
        if match:
            name, point, label = match.groups()
            offset = POINT_NAMES.index(point) * 5
            reading = re.search(r"reading (\d)", label)
            field = int(reading.group(1)) + 1 if reading else 0 if label.startswith("pack") else 1
            return self.points[name][offset + field]
        for key, value in (("Measured R_TOP", "119800"), ("Measured R_BOT", "100100"), ("model", "model"),
                           ("wiring photo", self.photo), ("ADC_CAL printed by the round1", "1.00"),
                           ("ADC_CAL printed by the round2", "1.0638"), ("DIVIDER_RATIO", "2.20")):
            if key in prompt:
                return value
        return "yes"


class AuditBase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.photo = self.base / "photo.jpg"
        self.photo.write_bytes(b"audit photo bytes")
        self.files = {}
        for role, name in (("U6.rig_photo", "rig.jpg"), ("U6.clearance_photo", "clearance.jpg"),
                           ("U6.scale_photo", "scale.jpg"), ("U6.video", "cycles.mp4"),
                           ("U6.press_boot_log", "press.log")):
            (self.base / name).write_bytes(f"{name} audit fixture".encode())
            self.files[role] = str(self.base / name)

    def run_unit(self, module, unit, directory, ask, *, mode="synthetic", resume=False, **options):
        self.last = ask
        with open_session(directory, unit=unit, mode=mode, resume=resume, notice=lambda message: None) as session:
            return getattr(module, f"record_{unit.lower()}")(session, ask=ask, notice=lambda message: None, **options)

    def u6(self, directory, limit=10**6, *, mode="synthetic", resume=False, restore=None, **overrides):
        return self.run_unit(u6_session, "U6", directory, U6Responder(self.files, limit, **overrides),
                             mode=mode, resume=resume, restore=restore)

    def u5(self, directory, limit=10**6, *, resume=False, restore=None, **overrides):
        return self.run_unit(u5_session, "U5", directory, U5Responder(str(self.photo), limit, **overrides),
                             resume=resume, restore=restore)

    def u4(self, directory, limit=10**6, *, resume=False, restore=None, not_built=False):
        return self.run_unit(u4_session, "U4", directory, U4Responder(str(self.photo), limit, not_built),
                             resume=resume, restore=restore)

    def cli(self, directory, *args, mode="synthetic", inp=""):
        run = subprocess.run([sys.executable, "-B", str(TOOLS / "session_recorder.py"), "--mode", mode,
                              "--resume", str(directory), *args], env=ENV, input=inp,
                             capture_output=True, text=True, timeout=60)
        return run.returncode, run.stdout, run.stderr


class MagnitudeTest(AuditBase):
    def test_absurd_decimals_are_refused_at_the_prompt(self):
        for raw in ("1e101", "1E+99999999", "-1e-101", "1e-9999999"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_answer("decimal", raw)
        for raw, text in (("1e100", "1E+100"), ("0", "0"), ("-0.5", "-0.5"), ("1e-100", "1E-100")):
            self.assertEqual(str(parse_answer("decimal", raw)), text)

    def test_u6_scale_overflow_is_retried_instead_of_wedging_the_run(self):
        directory = self.base / "u6"
        asked = U6Responder(self.files)
        original = asked.answer
        queue = ["1e9999999"]
        asked.answer = lambda prompt: queue.pop() if prompt.startswith("U6.scale_g.upper") and queue else original(prompt)
        report = self.run_unit(u6_session, "U6", directory, asked)
        self.assertEqual(report["packets"], {"U6.packet": 4})
        self.assertEqual(sum(p.startswith("U6.scale_g.upper") for p in asked.prompts), 2)
        self.assertEqual(self.cli(directory)[0], 1)

    def test_u5_resistor_value_cannot_exceed_the_command_line(self):
        directory = self.base / "u5"
        asked = U5Responder(str(self.photo))
        queue = ["1e9999999"]
        original = asked.answer
        asked.answer = lambda prompt: queue.pop() if "Measured R_TOP" in prompt and queue else original(prompt)
        report = self.run_unit(u5_session, "U5", directory, asked)
        self.assertEqual(report["packets"], {"U5.packet": 4})
        self.assertEqual(sum("Measured R_TOP" in p for p in asked.prompts), 2)


class IntegrityTest(AuditBase):
    def setUp(self):
        super().setUp()
        self.source = self.base / "source"
        self.u6(self.source)
        self.u6(self.source, 0, resume=True, restore="confirmed")
        self.assertEqual(self.cli(self.source)[0], 0)

    def clone(self, name):
        target = self.base / name
        shutil.copytree(self.source, target)
        return target

    def refused(self, directory, expected, *args, **options):
        code, stdout, stderr = self.cli(directory, *args, **options)
        self.assertEqual(code, 2, stderr)
        self.assertEqual(stdout, "")
        self.assertIn(expected, stderr)

    def test_journal_tampering_is_refused(self):
        lines = (self.source / "journal.jsonl").read_text().splitlines(keepends=True)
        gate = next(i for i, line in enumerate(lines) if "U6.setup.auto_cycle" in line)
        swing = next(i for i, line in enumerate(lines) if "U6.swing_deg.upper" in line)
        cases = {
            "dropped": (lines[:10] + lines[11:], "sequence"),
            "swapped": (lines[:10] + [lines[11], lines[10]] + lines[12:], "sequence"),
            "gate-flip": (lines[:gate] + [lines[gate].replace("true", "false")] + lines[gate + 1:], "checksum"),
            "value": (lines[:swing] + [lines[swing].replace('"13"', '"14"')] + lines[swing + 1:], "checksum"),
            "duplicate-last": (lines + lines[-1:], "sequence"),
            "blank-line": (lines[:5] + ["\n"] + lines[5:], "Malformed"),
            "garbage": (lines + ["garbage\n"], "Malformed"),
            "empty": ([], "run_start"),
        }
        for name, (changed, expected) in cases.items():
            with self.subTest(name):
                directory = self.clone(name)
                (directory / "journal.jsonl").write_text("".join(changed))
                self.refused(directory, expected)

    def test_interrupted_final_entry_is_discarded_but_committed_files_stay_verified(self):
        directory = self.clone("torn")
        journal = directory / "journal.jsonl"
        journal.write_bytes(journal.read_bytes()[:-25])
        code, stdout, stderr = self.cli(directory)
        self.assertEqual((code, json.loads(stdout)["state"]), (0, "handoff ready"), stderr)

    def test_file_tampering_is_refused(self):
        committed = sorted(path for path in self.source.iterdir() if path.name != "journal.jsonl")
        for index, name in enumerate(("append", "delete", "symlink", "hardlink", "fifo-dir")):
            with self.subTest(name):
                directory, target = self.clone(name), self.base / name / committed[index % len(committed)].name
                if name == "append":
                    target.write_bytes(target.read_bytes() + b"x")
                    self.refused(directory, "SHA-256 changed")
                elif name == "delete":
                    target.unlink()
                    self.refused(directory, "No such file")
                elif name == "symlink":
                    data = target.read_bytes()
                    target.unlink()
                    (directory / "elsewhere").write_bytes(data)
                    target.symlink_to(directory / "elsewhere")
                    self.refused(directory, "symlink")
                elif name == "hardlink":
                    os.link(target, directory / "second-name")
                    self.refused(directory, "regular saved file")
                else:
                    os.mkfifo(directory / "pipe")
                    self.refused(directory, "Unpublished path")

    def test_stray_regular_file_is_reported_not_committed(self):
        directory = self.clone("stray")
        (directory / "stray.txt").write_text("x")
        code, stdout, stderr = self.cli(directory)
        report = json.loads(stdout)
        self.assertEqual((code, report["unpublished"]), (0, ["stray.txt"]), stderr)

    def test_mode_and_unit_must_match_the_journal(self):
        self.refused(self.clone("mode"), "mode", mode="real")
        self.refused(self.clone("unit"), "unit", "--unit", "U4")


class VerdictTest(AuditBase):
    def test_real_u6_verdicts_and_separation(self):
        for name, trial, verdict, ready in (("pass", ("20", "20", "0"), 0, "handoff ready"),
                                            ("fail", ("20", "19", "0"), 3, "handoff ready"),
                                            ("invalid", ("19", "19", "0"), 2, "unfinished"),
                                            ("overlap", ("20", "25", "0"), 2, "unfinished")):
            with self.subTest(name):
                directory = self.base / name
                overrides = {f"U6.trial.{key}": value for key, value in
                             zip(("trials", "toggles_ok", "double_toggles"), trial)}
                first = self.u6(directory, mode="real", **overrides)
                self.assertEqual((first["state"], first["restore"]), ("unfinished", "pending"))
                self.assertEqual(first["packets"], {"U6.packet": verdict})
                done = self.u6(directory, 0, mode="real", resume=True, restore="confirmed")
                self.assertEqual((done["state"], done["validator_exit"]), (ready, verdict))
                self.assertTrue(path_name_starts(done["record"], "real-"))

    def test_real_runs_refuse_synthetic_copies_and_marker_bytes(self):
        marked = self.base / "marked.log"
        marked.write_bytes(b"SYNTHETIC copy of a log")
        named = self.base / "synthetic-rig.jpg"
        named.write_bytes(b"photo")
        for path, expected in ((marked, "synthetic contents"), (named, "synthetic copy")):
            with self.subTest(path.name), open_session(self.base / f"real-{path.name}", unit="U6", mode="real") as session:
                with self.assertRaisesRegex(ValueError, expected):
                    session.attach("attach", "U6.video", path)
                self.assertEqual(session.files, {})

    def test_descriptive_scale_never_changes_the_validator_verdict(self):
        for index, grams in enumerate(("0", "1", "300", "100000")):
            with self.subTest(grams=grams):
                report = self.u6(self.base / f"scale-{index}", **{"U6.scale_g.upper": grams, "U6.scale_g.lower": grams})
                record = json.loads((self.base / f"scale-{index}" / report["record"]).read_text())
                self.assertEqual(record["scale_g"], [float(grams)] * 2)
                self.assertAlmostEqual(record["force_n"][0], float(grams) * 0.00981)
                self.assertEqual(report["validator_exit"], 0)

    def test_u5_pin_stop_is_strictly_above_3_3_v_and_precedes_serial_prompts(self):
        first_pin = "round1 4.0 V: GPIO34"
        edge = self.u5(self.base / "edge", **{first_pin: "3.3"})
        self.assertNotEqual(edge["state"], "stopped")
        directory = self.base / "over"
        asked = U5Responder(str(self.photo), **{first_pin: "3.30001"})
        report = self.run_unit(u5_session, "U5", directory, asked)
        self.assertEqual((report["state"], report["restore"]), ("stopped", "pending"))
        self.assertFalse(any("reading 1" in prompt for prompt in asked.prompts))
        again = self.u5(directory, 0, resume=True)
        self.assertEqual((again["state"], again["restore"]), ("stopped", "pending"))
        done = self.u5(directory, 0, resume=True, restore="confirmed")
        self.assertEqual((done["state"], done["restore"]), ("stopped", "confirmed"))

    def test_u5_real_pass_and_fail_verdicts(self):
        for name, cal, exit_code in (("u5_verify_pass.csv", "1.0638", 0), ("u5_verify_fail.csv", "1.0638", 3)):
            with self.subTest(name):
                directory = self.base / name
                asked = U5Responder(str(self.photo))
                asked.points["round2"] = points(name)
                report = self.run_unit(u5_session, "U5", directory, asked, mode="real")
                self.assertEqual(report["packets"], {"U5.packet": exit_code})
                self.assertEqual(report["state"], "stopped" if exit_code else "unfinished")


def path_name_starts(path, prefix):
    return str(path).startswith(prefix)


class InterruptionTest(AuditBase):
    """Cut every flow after each answer, then resume with all gates re-asked."""

    def check(self, run, keys, stride=1):
        reference = self.base / "reference"
        first = run(reference)
        total = self.last.count
        if first["restore"] == "pending":
            first = run(reference, 0, resume=True, restore="confirmed")
        self.assertEqual(first["state"], "handoff ready", first["missing"])
        want = {key: bool(first.get(key)) for key in keys}
        for cut in range(0, total, stride):
            directory = self.base / f"cut-{cut}"
            run(directory, cut)
            report = run(directory, resume=True)
            if report["restore"] == "pending":
                report = run(directory, 0, resume=True, restore="confirmed")
            self.assertEqual(report["state"], "handoff ready", (cut, report["missing"]))
            self.assertEqual({key: bool(report.get(key)) for key in keys}, want)

    def test_u6_every_cut_point_recovers_to_handoff(self):
        self.check(self.u6, ("record", "meta", "packet"))

    def test_u4_every_cut_point_recovers_to_handoff(self):
        self.check(lambda d, limit=10**6, **kw: self.u4(d, limit, not_built=True, **kw), ("record", "packet"), stride=2)

    def test_u5_sampled_cut_points_recover_to_handoff(self):
        self.check(self.u5, ("round1_csv", "round2_csv", "meta", "packet"), stride=9)


class StopTest(AuditBase):
    def test_u6_fault_tokens_stop_at_any_prompt_and_stay_stopped(self):
        tokens = ("/heat", "/buzz", "/stall", "/binding", "/contact", "/drag", "/motion", "/reset")
        for position in range(1, 31):
            token = tokens[position % len(tokens)]
            with self.subTest(position=position, token=token):
                directory = self.base / f"u6-{position}"
                asked = U6Responder(self.files)
                original = asked.answer
                asked.answer = lambda prompt, original=original, position=position, token=token: (
                    token if asked.count == position else original(prompt))
                report = self.run_unit(u6_session, "U6", directory, asked)
                self.assertEqual((report["state"], report["restore"]), ("stopped", "pending"))
                self.assertIn("U6.flash_main_restored", report["missing"])
                self.assertEqual(len(asked.prompts), position)
                again = self.u6(directory, 0, resume=True)
                self.assertEqual((again["state"], again["restore"]), ("stopped", "pending"))
                done = self.u6(directory, 0, resume=True, restore="confirmed")
                self.assertEqual((done["state"], done["restore"]), ("stopped", "confirmed"))

    def test_u4_documented_stops_at_any_steady_prompt(self):
        for position, token in ((12, "/wake"), (20, "/fuse"), (28, "/unsettled"), (32, "/high 1.5"), (14, "/stop")):
            with self.subTest(position=position, token=token):
                directory = self.base / f"u4-{position}"
                asked = U4Responder(str(self.photo))
                original = asked.answer
                asked.answer = lambda prompt, original=original, position=position, token=token: (
                    token if asked.count == position else original(prompt))
                report = self.run_unit(u4_session, "U4", directory, asked)
                self.assertEqual(report["state"], "stopped")
                self.assertEqual(len(asked.prompts), position)
                self.assertEqual(self.u4(directory, 0, resume=True)["state"], "stopped")

    def test_u4_invalid_high_value_pauses_without_stopping(self):
        for token in ("/high", "/high 0.5", "/high abc", "/high 1.0"):
            with self.subTest(token=token):
                asked = U4Responder(str(self.photo))
                original = asked.answer
                asked.answer = lambda prompt, original=original, token=token: (
                    token if prompt.startswith("U4.a.window_1.readings_ma.1") else original(prompt))
                report = self.run_unit(u4_session, "U4", self.base / f"u4{abs(hash(token))}", asked)
                self.assertEqual((report["state"], report["paused"]), ("unfinished", True))


class OfflineChildrenTest(AuditBase):
    def test_every_child_process_is_git_or_an_offline_validator(self):
        calls = []
        real = subprocess.run

        def spy(args, *a, **kw):
            calls.append((list(args), kw.get("env")))
            return real(args, *a, **kw)

        with patch.object(subprocess, "run", spy):
            self.u4(self.base / "u4", not_built=True)
            self.u5(self.base / "u5")
            self.u6(self.base / "u6")
        self.assertTrue(calls)
        packets = {"u4_packet.py", "u5_packet.py", "u6_packet.py"}
        for args, env in calls:
            if args[0] == "git":
                self.assertEqual(args[1:3], ["-C", str(TOOLS.parent)])
            elif args[0] == "sh":
                self.assertEqual(args[1:3], [str(TOOLS / "bench.sh"), "u5-calc"])
                self.assertEqual(env, OFFLINE)
            else:
                self.assertEqual((args[0], args[1], Path(args[2]).name in packets), (sys.executable, "-IB", True))
                self.assertEqual(env, OFFLINE)


if __name__ == "__main__":
    unittest.main()
