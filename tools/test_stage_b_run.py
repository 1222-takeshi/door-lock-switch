"""Exercise the Stage B runner on a pty with saved logs and a stub CLI."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pty
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
from stage_b_checklist import ITEMS

HERE = Path(__file__).resolve().parent
RESTORE = "[boot] 電池 87%\n[sleep] deep sleep へ移行します\n"
U2 = RESTORE + ("[timer] 電池 87% / 十分\n[lock] ドアが開いているため施錠しません\n"
                "[sleep] deep sleep へ移行します\n") * 2
GATES = ("u2-pass", "production-restored", "photo-review", "power-off", "resistors",
         "button", "servo-leads", "common-ground", "external-5v-off", "usb-only", "u3-go")
SHUTDOWN = ("1. switch the external 5 V servo supply OFF. 2. unplug USB. "
            "3. disconnect external power. Then report.")
PENDING = "SERVO SUPPLY MAY STILL BE ON - SWITCH IT OFF"
SLEEP = "[sleep] deep sleep へ移行します\n"
UP, LOW = "[light] 照明スイッチを押しました：上側\n", "[light] 照明スイッチを押しました：下側\n"
# Canned serial data for monitor calls 1-7: boot, t1-t4, cycle, t5.
CAPTURES = [RESTORE, UP + SLEEP, LOW + SLEEP, UP + SLEEP, LOW + SLEEP, RESTORE, UP + SLEEP]
SEGMENTS = ("boot", "t1", "t2", "t3", "t4", "cycle", "t5")
QUESTIONS = {
    "heat_or_smell": "Any heat or an unusual smell",
    "buzzing": "Any buzzing, binding",
    "motion": "Did the horn or anything else move when no tap",
    "repeat": "Did a press repeat",
    "reset": "Did the ESP32 reset",
    "horn_motion": "Did the horn go to centre",
    "led_blink": "Did the LED blink",
    "en_pressed": "Was EN pressed",
    "same_side_as_t1": "Was the t5 press",
}
STAGES = ("gates", "port", "upload", "boot", "servo1", "t1", "t2", "t3", "t4", "cycle-gate", "cycle",
          "servo2", "t5", "finish")
STUB = """#!{python}
import os
import sys
import time
from pathlib import Path

home = Path(os.environ["HOME"])
args = sys.argv[1:]
with (home / "calls").open("a") as calls:
    print(" ".join(args), file=calls)
if args == ["version"]:
    print("synthetic version")
elif args == ["core", "list"]:
    if os.environ.get("HANG_DOCTOR") == "1":
        (home / "doctor-pid").write_text(str(os.getpid()))
        os.execvp("sleep", ["sleep", "20"])
    if os.environ.get("FAIL_DOCTOR") != "1":
        print("esp32:esp32 4.0.0")
elif args == ["lib", "list"]:
    print("ESP32Servo 3.2.1")
elif args[0] == "compile":
    pass
elif args[0] == "upload":
    if not os.isatty(0):
        sys.exit(99)  # the operator's terminal must reach the upload, not a pipe
    (home / "upload-ran").touch()
    if "UNLINK_PORT" in os.environ:
        Path(os.environ["UNLINK_PORT"]).unlink()
    if os.environ.get("HANG") == "upload":
        (home / "upload-pid").write_text(str(os.getpid()))
        time.sleep(30)
    sys.exit(int(os.environ.get("FAIL_UPLOAD") == "1"))
elif args[0] == "monitor":
    n = sum(1 for line in (home / "calls").read_text().splitlines() if line.startswith("monitor "))
    data = home / "mon" / str(n)
    if data.exists():
        print(data.read_text(), end="", flush=True)
    if (home / "mon" / f"{{n}}.early").exists():
        sys.exit(0)
    (home / "mon" / f"{{n}}.pid").write_text(str(os.getpid()))
    time.sleep(30)
else:
    sys.exit(99)
"""
# Stands in for serial_capture.py in the fixture checkout. It fails on request, else runs the real tool.
CAPTURE_WRAPPER = """import os
import runpy
import sys

spec = os.environ.get("CAPTURE_FAIL", "")
out = sys.argv[sys.argv.index("--out") + 1]
if spec and spec.split(":")[0] in out:
    if spec.endswith(":missing"):
        sys.exit(2)
    with open(out, "x") as saved:
        saved.write("[2000-01-01 00:00:00.000] [boot] synthetic\\n")
    sys.exit(3)
runpy.run_path({real!r}, run_name="__main__")
"""


class Session:
    def __init__(self, test, argv, env):
        self.master, slave = pty.openpty()
        self.screen = ""
        self.cursor = 0
        try:
            self.proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave,
                                         start_new_session=True, env=env, cwd=test.repo)
        finally:
            os.close(slave)
        test.addCleanup(self.close)

    def read(self, prompt=None):
        until = time.monotonic() + 5
        while prompt is None or prompt not in self.screen[self.cursor:]:
            ready, _, _ = select.select([self.master], [], [], max(0, until - time.monotonic()))
            if not ready:
                break
            try:
                data = os.read(self.master, 4096)
            except OSError:
                break  # The pty master gets EIO when the slave closes on Linux.
            if not data:
                break
            self.screen += data.decode(errors="replace")
        if prompt is not None:
            assert prompt in self.screen[self.cursor:], (prompt, self.screen)
            self.cursor = self.screen.index(prompt, self.cursor) + len(prompt)

    def send(self, answer):
        os.write(self.master, answer.encode() + b"\n")

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        os.close(self.master)


class RunnerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.repo = self.tmp / "repo"
        self.tools = self.repo / "tools"
        self.tools.mkdir(parents=True)
        for name in ("stage_b_run.py", "bench_runner.py", "stage_b_checklist.py",
                     "bench.sh", "preflight.py", "bench_log.py", "restore_log.py"):
            shutil.copy(HERE / name, self.tools)
        self.write(self.tools / "serial_capture.py", CAPTURE_WRAPPER.format(real=str(HERE / "serial_capture.py")))
        for name in ("firmware/door_lock.ino", "firmware/battery_estimator.h", "firmware/light_press.h",
                     "tools/light_servo_bench/light_servo_bench.ino"):
            self.write(self.repo / name, "// synthetic fixture\n")
        # Put the fixture first for subprocesses even on hosts with a system CLI.
        home = self.tmp / "home"
        data, user = home / "data", home / "user"
        self.write(data / "packages/esp32/hardware/esp32/4.0.0/platform.txt", "")
        self.write(user / "libraries/ESP32Servo/library.properties", "name=ESP32Servo\nversion=3.2.1\n")
        self.calls = home / "calls"
        cli = home / ".local/bin/arduino-cli"
        self.write(cli, STUB.format(python=sys.executable))
        cli.chmod(0o755)
        (self.tmp / "build-tmp").mkdir()
        self.env = dict(PATH=f"{cli.parent}:/usr/bin:/bin", HOME=str(home), TMPDIR=str(self.tmp / "build-tmp"),
                        ARDUINO_DIRECTORIES_DATA=str(data), ARDUINO_DIRECTORIES_USER=str(user))
        self.git("init", "-q")
        self.commit = self.commit_fixture()
        self.u2, self.restore = self.tmp / "u2 log.txt", self.tmp / "restore.txt"
        self.u2.write_text(U2, encoding="utf-8")
        self.restore.write_text(RESTORE, encoding="utf-8")
        self.port = self.tmp / "tty FAKE0"
        self.port.touch()
        self.port2 = self.tmp / "tty FAKE1"
        self.port2.touch()
        self.run_dir = self.tmp / "run"
        self.monitor()

    @staticmethod
    def write(path, text):
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env, text=True, timeout=5).strip()

    def commit_fixture(self):
        self.git("add", ".")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "commit", "-qm", "synthetic fixture")
        return self.git("rev-parse", "HEAD")

    def argv(self, *extra):
        return [sys.executable, "-I", str(self.tools / "stage_b_run.py"),
                "--run-dir", str(self.run_dir), "--u2-log", str(self.u2),
                "--restore-log", str(self.restore), *extra]

    def start(self, *extra, **env):
        return Session(self, self.argv(*extra), dict(self.env, **env))

    def resume(self, *extra, **env):
        argv = [sys.executable, "-I", str(self.tools / "stage_b_run.py"),
                "--resume", str(self.run_dir), *extra]
        return Session(self, argv, dict(self.env, **env))

    def finish(self, session, status, *, shutdown=False, answer="", locked=False):
        if shutdown:
            session.read("Type 'servo-power-off' to record shutdown")
            session.send(answer)
        session.read()
        self.assertEqual(session.proc.wait(timeout=2), status, session.screen)
        self.assertEqual((self.run_dir / "run.lock").exists(), locked)
        if shutdown:
            self.assertIn(SHUTDOWN, session.screen)
        return session.screen

    # ----- canned serial data and the stage-by-stage driver -----------------

    def monitor(self, *data, early=()):
        """Canned stub monitor output for calls 1..; None leaves a call silent. early: calls that end at once."""
        mon = self.calls.parent / "mon"
        shutil.rmtree(mon, ignore_errors=True)
        mon.mkdir()
        for number, text in enumerate(data or CAPTURES, 1):
            if text is not None:
                (mon / str(number)).write_text(text)
        for number in early:
            (mon / f"{number}.early").touch()

    def reset(self, name, *data, early=()):
        """A fresh run directory and stub state for a subtest."""
        self.run_dir = self.tmp / name
        self.calls.unlink(missing_ok=True)
        (self.calls.parent / "upload-ran").unlink(missing_ok=True)
        self.monitor(*data, early=early)

    def observe(self, session, segment, *, yes=None):
        items = ["heat_or_smell", "buzzing", "motion"]
        if segment.startswith("t"):
            items += ["repeat", "reset", "horn_motion", "led_blink"]
        elif segment == "cycle":
            items.append("en_pressed")
        if segment == "t5":
            items.append("same_side_as_t1")
        for item in items:
            session.read(QUESTIONS.get(item, item))
            session.read("(yes/no): ")
            session.send("yes" if item == yes else ("yes" if item in ("horn_motion", "same_side_as_t1") else "no"))
            if item == yes:
                return True
            if item == "led_blink" and segment == "t1":
                session.read("viewed from the horn side: ")
                session.send("clockwise")
        return False

    def flow(self, session, until, *, start="gates", yes=None, port2=None, retries=None):
        """Answer every prompt from stage `start` up to (not including) `until`; None runs to the end.

        yes: (segment, item) that gets 'yes'. retries: {segment: n} incomplete attempts, each followed by
        'yes' to the retry prompt."""
        for stage in STAGES[STAGES.index(start):STAGES.index(until) if until else None]:
            if stage == "gates":
                self.answer_gates(session)
            elif stage == "port":
                session.send(str(self.port))
            elif stage == "upload":
                session.read("Retype the full port name to proceed: ")
                session.send(str(self.port))
                session.read("Type UPLOAD to continue")
                session.send("UPLOAD")
            elif stage in ("servo1", "servo2"):
                session.read("Type 'servo-power-on' to confirm: ")
                session.send("servo-power-on")
                session.read("Did anything move after the external 5 V was switched on? (yes/no): ")
                session.send("no")
            elif stage == "cycle-gate":
                session.read("Type 'servo-power-off' to confirm: ")
                session.send("servo-power-off")
                session.read("Port after replug")
                session.send(str(port2 or self.port))
            elif stage == "finish":
                session.read("Type 'servo-power-off' to confirm: ")
                session.send("servo-power-off")
                session.read("Type 'power-down' to confirm: ")
                session.send("power-down")
                for prompt in ("Supply used: ", "Photo reference: ", "Video reference: ", "Board marking: "):
                    session.read(prompt)
                    session.send(f"typed {prompt.strip(': ').lower()}")
            else:
                for _ in range((retries or {}).get(stage, 0)):
                    self.observe(session, stage)
                    session.read(f"Retry {stage} capture? (yes/no): ")
                    session.send("yes")
                if self.observe(session, stage, yes=yes[1] if yes and yes[0] == stage else None):
                    return

    def events(self, *names):
        return [r for r in self.journal() if r["event"] in names]

    def monitor_calls(self):
        text = self.calls.read_text() if self.calls.exists() else ""
        return [line for line in text.splitlines() if line.startswith("monitor ")]

    def assert_no_children_left(self, *names):
        for name in names:
            pid_file = self.calls.parent / name
            self.assertTrue(pid_file.exists(), name)
            state = subprocess.run(["ps", "-o", "stat=", "-p", pid_file.read_text().strip()],
                                   capture_output=True, env=self.env, text=True, timeout=5).stdout.strip()
            self.assertTrue(not state or state.startswith("Z"), state)

    def wait_for(self, path, timeout=10):
        deadline = time.monotonic() + timeout
        while not path.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(path.exists(), path)

    def journal(self):
        return [json.loads(line) for line in (self.run_dir / "journal.jsonl").read_text().splitlines()]

    def assert_journal_chain(self):
        checksum = ""
        for seq, record in enumerate(self.journal(), 1):
            recorded = record.pop("checksum")
            self.assertEqual(record["seq"], seq)
            checksum = hashlib.sha256(checksum.encode() + json.dumps(record, sort_keys=True).encode()).hexdigest()
            self.assertEqual(recorded, checksum)

    def answer_gates(self, session, *, stop=None, answer=""):
        wording = dict(ITEMS)
        for gate in GATES:
            flag = "power-off-rewiring" if gate == "power-off" else gate
            if flag in wording:
                session.read(wording[flag])
            session.read(f"Type '{gate}'")
            session.send(answer if gate == stop else gate)
            if gate == stop:
                return
            if gate in ("photo-review", "u3-go"):
                session.read("Reference text:")
                session.send("  review message 42  ")
        session.read("Port:")

    def test_requires_tty_on_stdin_and_stdout(self):
        master, slave = pty.openpty()
        try:
            for stdin, stdout in ((slave, subprocess.PIPE), (subprocess.PIPE, slave)):
                with self.subTest(stdin=stdin, stdout=stdout):
                    result = subprocess.run(self.argv(), stdin=stdin, stdout=stdout, stderr=subprocess.PIPE,
                                            env=self.env, timeout=5)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn(b"must be a terminal", result.stderr)
            self.assertFalse(self.run_dir.exists())
            self.assertFalse(self.calls.exists())
        finally:
            os.close(slave)
            os.close(master)

    def test_invalid_entry_is_refused_before_checks(self):
        for kind in ("missing", "symlink", "fifo", "inside", "aliased inside", "existing",
                     "segment length", "port flag", "confirm flag", "resume", "retry flag", "environment"):
            with self.subTest(kind=kind):
                self.run_dir = self.tmp / kind
                extra, env = (), {}
                self.restore.unlink(missing_ok=True)
                if kind == "symlink":
                    self.restore.symlink_to(self.u2)
                elif kind == "fifo":
                    os.mkfifo(self.restore)
                elif kind != "missing":
                    self.restore.write_text(RESTORE, encoding="utf-8")
                if kind == "inside":
                    self.run_dir = self.repo / "new"
                elif kind == "aliased inside":
                    alias = self.tmp / "alias"
                    alias.symlink_to(self.repo, target_is_directory=True)
                    self.run_dir = alias / "new"
                elif kind == "existing":
                    self.run_dir.mkdir()
                elif kind == "segment length":
                    extra = ("--segment-seconds", "61")
                elif kind == "port flag":
                    extra = ("--port", str(self.port))
                elif kind == "confirm flag":
                    extra = ("--u2-pass",)
                elif kind == "resume":
                    extra = ("--resume", str(self.run_dir))
                elif kind == "retry flag":
                    extra = ("--allow-reupload", "b4")
                elif kind == "environment":
                    env = {"BENCH_DRY_RUN": ""}
                self.finish(self.start(*extra, **env), 2)
                self.assertFalse(self.calls.exists())
                self.assertEqual(self.run_dir.exists(), kind == "existing")

    def test_prerequisite_failures_stop_before_gates(self):
        for failed, text, child_status, runner_status in (
                ("preflight", "findings present", 1, 3),
                ("doctor", "doctor: problems found", 1, 3),
                ("u2", "INCOMPLETE U2", 1, 3), ("u2", "STOP at line", 3, 3),
                ("restore", "INCOMPLETE restore", 1, 3), ("restore", "STOP at line", 3, 3),
                ("restore", "synthetic analyzer error", 2, 2)):
            with self.subTest(failed=failed, child_status=child_status):
                self.run_dir = self.tmp / f"{failed}-{child_status}"
                self.u2.write_text(U2, encoding="utf-8")
                self.restore.write_text(RESTORE, encoding="utf-8")
                dirty = self.repo / "unexpected.txt"
                env = {}
                if failed == "preflight":
                    dirty.touch()
                elif failed == "doctor":
                    env = {"FAIL_DOCTOR": "1"}
                elif child_status == 2:
                    self.write(self.tools / "restore_log.py",
                               "print('synthetic analyzer error')\nraise SystemExit(2)\n")
                    self.commit_fixture()
                else:
                    log = self.u2 if failed == "u2" else self.restore
                    log.write_text("" if child_status == 1 else "Rebooting...\n")
                screen = self.finish(self.start(**env), runner_status, shutdown=runner_status == 3)
                self.assertIn(text, screen)
                self.assertNotIn("Type 'u2-pass'", screen)
                results = [r["returncode"] for r in self.journal() if r["event"] == "child_done"]
                order = ("preflight", "doctor", "u2", "restore")
                self.assertEqual(results, [0] * order.index(failed) + [child_status])
                if failed == "preflight":
                    self.assertFalse(self.calls.exists())
                    dirty.unlink()

    def test_every_gate_requires_the_exact_word(self):
        for index, gate in enumerate(GATES):
            with self.subTest(gate=gate):
                self.run_dir = self.tmp / gate
                session = self.start(U2_PASS="1", PORT=str(self.port))
                self.answer_gates(session, stop=gate, answer="" if index % 2 else "wrong")
                self.finish(session, 1, shutdown=True)
                journal = self.journal()
                gates = [(r["item"], r["confirmed"]) for r in journal if r["event"] == "gate"]
                self.assertEqual(gates, [(item, True) for item in GATES[:index]] + [(gate, False)])
                self.assertEqual((self.run_dir / "stage-b-checklist-01.txt").exists(), gate == "u3-go")
                self.assertNotIn("port_accepted", [r["event"] for r in journal])

    def test_blank_reference_does_not_confirm_the_gate(self):
        for gate in ("photo-review", "u3-go"):
            with self.subTest(gate=gate):
                self.run_dir = self.tmp / gate
                session = self.start()
                self.answer_gates(session, stop=gate, answer=gate)
                session.read("Reference text:")
                session.send("  ")
                self.finish(session, 1, shutdown=True)
                self.assertEqual([r["confirmed"] for r in self.journal()
                                  if r["event"] == "gate" and r["item"] == gate], [False])

    def test_checklist_error_refuses_before_u3_go_and_port(self):
        checklist = self.tools / "stage_b_checklist.py"
        self.write(checklist, checklist.read_text().replace("sys.exit(main())", "sys.exit(2)"))
        self.commit_fixture()
        session = self.start()
        for gate in GATES[:-1]:
            session.read(f"Type '{gate}'")
            session.send(gate)
            if gate == "photo-review":
                session.read("Reference text:")
                session.send("review 42")
        screen = self.finish(session, 2)
        self.assertNotIn("Type 'u3-go'", screen)
        self.assertNotIn("Port:", screen)
        self.assertEqual([r["returncode"] for r in self.journal() if r["event"] == "child_done"],
                         [0, 0, 0, 0, 2])

    def test_existing_checklist_is_never_overwritten(self):
        session = self.start()
        session.read("Stage B runner: upload and captures")
        checklist = self.run_dir / "stage-b-checklist-01.txt"
        checklist.write_text("existing output")
        self.answer_gates(session, stop="usb-only", answer="usb-only")
        screen = self.finish(session, 3, shutdown=True)
        self.assertNotIn("Type 'u3-go'", screen)
        self.assertEqual(checklist.read_text(), "existing output")
        self.assertEqual(len([r for r in self.journal() if r["event"] == "child_started"]), 4)

    def test_port_is_typed_and_must_be_retyped_before_any_upload(self):
        session = self.start(PORT="/ignored")
        self.answer_gates(session)
        self.assertEqual((self.run_dir / "run.lock").read_text(), f"{session.proc.pid}\n")
        self.assertIn("REFUSED", self.finish(self.start(), 2, locked=True))
        session.send(str(self.port))
        session.read("Retype the full port name to proceed: ")
        session.send(str(self.port) + "x")
        screen = self.finish(session, 2)
        self.assertIn("Port does not match", screen)
        self.assertEqual(self.calls.read_text().splitlines(), ["version", "core list", "lib list"])
        self.assertFalse((self.calls.parent / "upload-ran").exists())
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertFalse(list(self.tools.glob("__pycache__")))
        self.assertEqual(self.u2.read_bytes(), U2.encode())
        self.assertEqual(self.restore.read_bytes(), RESTORE.encode())
        journal = self.journal()
        self.assertEqual(journal[0]["commit"], self.commit)
        self.assertEqual(journal[-1]["outcome"], "refused")
        self.assertEqual([r["reason"] for r in journal if r["event"] == "port_refused"], ["port mismatch"])
        self.assert_journal_chain()
        commands = [r["argv"] for r in journal if r["event"] == "child_started"]
        self.assertEqual([Path(c[0] if c[0].endswith("bench.sh") else c[3]).name for c in commands],
                         ["preflight.py", "bench.sh", "bench_log.py", "restore_log.py", "stage_b_checklist.py"])
        self.assertCountEqual(commands[-1][4:], [f"--{flag}" for flag, _ in ITEMS])
        self.assertEqual([r["reference"] for r in journal if r["event"] == "gate" and "reference" in r],
                         ["  review message 42  "] * 2)
        self.assertEqual([r["port"] for r in journal if r["event"] == "port_accepted"], [str(self.port)])
        checklist = self.run_dir / "stage-b-checklist-01.txt"
        self.assertEqual(set(self.run_dir.iterdir()), {checklist, self.run_dir / "journal.jsonl"})
        self.assertIn("operator reports", checklist.read_text())
        digests = {r["path"]: r["sha256"] for r in journal if "sha256" in r}
        for path in (self.u2, self.restore, checklist):
            self.assertEqual(digests[str(path)], hashlib.sha256(path.read_bytes()).hexdigest())

    def test_invalid_ports_are_refused(self):
        for index, port in enumerate(("", "PORT", "-x", str(self.port) + " ", "/missing/path", "x\ty")):
            with self.subTest(port=port):
                self.run_dir = self.tmp / f"port-{index}"
                session = self.start(PORT=str(self.port))
                self.answer_gates(session)
                session.send(port)
                self.assertIn("PORT REFUSED", self.finish(session, 2))

    def test_changed_head_stops_the_run(self):
        session = self.start()
        self.answer_gates(session)
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "commit", "--allow-empty", "-qm", "changed HEAD")
        session.send(str(self.port))
        self.assertIn("HEAD differs", self.finish(session, 3, shutdown=True))
        self.assertEqual(self.journal()[-1]["outcome"], "stopped")

    def test_interruption_releases_lock_and_stops_doctor(self):
        for sig, hanging in ((signal.SIGINT, False), (signal.SIGTERM, True)):
            with self.subTest(signal=sig):
                self.run_dir = self.tmp / sig.name
                session = self.start(HANG_DOCTOR=str(int(hanging)))
                pid_file = self.calls.parent / "doctor-pid"
                if hanging:
                    deadline = time.monotonic() + 5
                    while not pid_file.exists() and time.monotonic() < deadline:
                        time.sleep(0.02)
                    self.assertTrue(pid_file.exists(), session.screen)
                else:
                    session.read("Type 'u2-pass'")
                session.proc.send_signal(sig)
                self.assertIn(SHUTDOWN, self.finish(session, 130))
                self.assertEqual(self.journal()[-1]["event"], "interrupted")
                if hanging:
                    pid = pid_file.read_text().strip()
                    state = subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True,
                                           env=self.env, text=True, timeout=5).stdout.strip()
                    self.assertTrue(not state or state.startswith("Z"), state)


    # ----- upload, captures and the rest of the session ---------------------

    def test_full_session_with_canned_logs(self):
        session = self.start("--segment-seconds", "1")
        self.flow(session, None)
        screen = self.finish(session, 0)
        self.assertNotIn(SHUTDOWN, screen)
        self.assertNotIn(PENDING, screen)
        self.assertIn("Never connect external 5 V to ESP32 5V, VIN or 3V3", screen)
        combined = self.run_dir / "u3-combined-01.txt"
        names = [f"u3-{segment}-01.txt" for segment in SEGMENTS]
        self.assertEqual(combined.read_text(), "".join((self.run_dir / n).read_text() for n in names))
        self.assertEqual(sorted(path.name for path in self.run_dir.iterdir()),
                         sorted(["journal.jsonl", "stage-b-checklist-01.txt", combined.name, *names,
                                 *(f"u3-partial-{n:02}.txt" for n in range(1, 5))]))
        # Partial copies are the accepted files so far, in order.
        for number in range(1, 5):
            self.assertEqual((self.run_dir / f"u3-partial-{number:02}.txt").read_text(),
                             "".join((self.run_dir / n).read_text() for n in names[:number + 1]))
        # Every saved file is listed with its SHA-256; the packet line is printed, never run.
        for path in self.run_dir.glob("u3-*.txt"):
            self.assertIn(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path}", screen)
        self.assertIn(f"python3 tools/u3_packet.py meta.json {combined}", screen)
        self.assertIn("Serial evidence only", screen)
        self.assertIn("COMPLETE U3 log sequence", screen)
        self.assertIn("first_press_direction: clockwise", screen)
        self.assertIn("supply: typed supply used", screen)
        self.assertNotIn("Excluded attempts", screen)
        journal = self.journal()
        self.assertEqual(journal[-1]["outcome"], "complete")
        self.assertFalse(journal[-1]["servo_power_pending"])
        self.assertEqual([r["returncode"] for r in journal if r["event"] == "analysis_done"],
                         [0, 1, 1, 1, 1, 0, 0])
        # Order and power state.
        kinds = [(r["event"], r.get("item") or r.get("name") or r.get("segment")) for r in journal]

        def index(event, item, *, after=0):
            return kinds.index((event, item), after)
        self.assertLess(index("gate", "u3-go"), index("port_accepted", None))
        self.assertLess(index("upload_done", None), index("analysis_done", "boot"))
        self.assertLess(index("analysis_done", "boot"), index("gate", "servo-power-on"))
        self.assertLess(index("gate", "servo-power-on"), index("capture_started", "t1"))
        self.assertLess(index("capture_done", "t4"), index("gate", "servo-power-off"))
        self.assertLess(index("gate", "servo-power-off"), index("port_replugged", None))
        self.assertLess(index("port_replugged", None), index("capture_started", "cycle"))
        self.assertLess(index("gate", "servo-power-on", after=index("port_replugged", None)),
                        index("capture_started", "t5"))
        self.assertLess(index("analysis_done", "combined"), index("gate", "power-down"))
        gates = [(r["item"], r.get("servo_power_pending")) for r in journal
                 if r["event"] == "gate" and r["item"].startswith("servo-power")]
        self.assertEqual(gates, [("servo-power-on", True), ("servo-power-off", False),
                                 ("servo-power-on", True), ("servo-power-off", False)])
        # One child at a time, and nothing is asked while a capture runs.
        depth = 0
        for record in journal:
            depth += record["event"] == "child_started"
            depth -= record["event"] == "child_done"
            self.assertIn(depth, (0, 1))
            if depth:
                self.assertNotIn(record["event"], ("gate", "observation", "port_replugged", "retry"))
        commands = [r["argv"] for r in journal if r["event"] == "child_started"]
        captures = [c for c in commands if c[-1] != "doctor" and any(a.endswith("serial_capture.py") for a in c)]
        self.assertEqual(len(captures), 7)
        self.assertEqual(["--reset" in argv for argv in captures],
                         [True, False, False, False, False, True, False])
        for argv in captures:
            self.assertEqual(argv[argv.index("--seconds") + 1], "1")
            self.assertEqual(argv[argv.index("--port") + 1], str(self.port))
        self.assertEqual([c for c in commands if c[0].endswith("bench.sh") and c[1] == "flash-main"],
                         [[str(self.tools / "bench.sh"), "flash-main", str(self.port)]])
        self.assertEqual([c.split()[0] for c in self.calls.read_text().splitlines()],
                         ["version", "core", "lib", "compile", "upload"] + ["monitor"] * 7)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertFalse(list(self.tools.glob("__pycache__")))
        self.assertEqual(self.u2.read_bytes(), U2.encode())

    def test_retries_renamed_port_and_excluded_attempts(self):
        self.reset("retry", SLEEP, RESTORE, *CAPTURES[1:5], SLEEP, RESTORE, CAPTURES[6])
        session = self.start("--segment-seconds", "1")
        self.flow(session, None, port2=self.port2, retries={"boot": 1, "cycle": 1})
        screen = self.finish(session, 0)
        run = self.run_dir
        expected = ["boot-02", "t1-01", "t2-01", "t3-01", "t4-01", "cycle-02", "t5-01"]
        self.assertEqual((run / "u3-combined-01.txt").read_text(),
                         "".join((run / f"u3-{n}.txt").read_text() for n in expected))
        self.assertIn("Excluded attempts (kept, not in the combined file): "
                      f"{run}/u3-boot-01.txt, {run}/u3-cycle-01.txt", screen)
        self.assertEqual(self.journal()[-1]["outcome"], "complete")
        self.assertFalse((run / "u3-t1-02.txt").exists())
        self.assertEqual([r["item"] for r in self.events("gate") if r["item"] == "power-down"], ["power-down"])
        replug = self.events("port_replugged")
        self.assertEqual([(r["old"], r["new"], r["changed"]) for r in replug],
                         [(str(self.port), str(self.port2), True)])
        ports = [line.removeprefix("monitor -p ").removesuffix(" -c baudrate=115200")
                 for line in self.monitor_calls()]
        self.assertEqual(ports, [str(self.port)] * 6 + [str(self.port2)] * 3)

    def test_upload_confirmation_belongs_to_bench_sh_and_failure_is_unknown(self):
        self.assertNotIn("UPLOAD", (HERE / "stage_b_run.py").read_text())
        for name, answer, env in (("wrong-word", "no", {}), ("upload-fails", "UPLOAD", {"FAIL_UPLOAD": "1"})):
            with self.subTest(name):
                self.reset(name)
                session = self.start("--segment-seconds", "1", **env)
                self.flow(session, "upload")
                session.read("Retype the full port name to proceed: ")
                session.send(str(self.port))
                session.read("Type UPLOAD to continue")
                session.send(answer)
                screen = self.finish(session, 1, shutdown=True)
                self.assertIn("UNKNOWN UPLOAD", screen)
                self.assertNotIn("Steps done: b0, b1, b2, b3, b4", screen)
                self.assertEqual(self.journal()[-1]["outcome"], "unknown_upload")
                self.assertEqual(self.events("upload_done")[0]["outcome"], "unknown")
                self.assertEqual((self.calls.parent / "upload-ran").exists(), answer == "UPLOAD")
                self.assertEqual(self.monitor_calls(), [])
                self.assertFalse(list(self.run_dir.glob("u3-*")))

    def test_lost_port_changed_head_and_existing_capture_name_stop_after_upload(self):
        for name, env in (("lost-port", {"UNLINK_PORT": str(self.tmp / "tty GONE")}),
                          ("changed-head", {}), ("existing-name", {})):
            with self.subTest(name):
                self.reset(name)
                gone = self.tmp / "tty GONE"
                gone.touch()
                self.port, saved = (gone, self.port) if name == "lost-port" else (self.port, None)
                session = self.start("--segment-seconds", "1", **env)
                self.flow(session, "upload")
                session.read("Retype the full port name to proceed: ")
                session.send(str(self.port))
                session.read("Type UPLOAD to continue")
                if name == "changed-head":
                    self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                             "commit", "--allow-empty", "-qm", "changed HEAD")
                elif name == "existing-name":
                    (self.run_dir / "u3-boot-01.txt").write_text("existing\n")
                session.send("UPLOAD")
                screen = self.finish(session, 3, shutdown=True)
                self.assertEqual(self.monitor_calls(), [])
                self.assertEqual(self.journal()[-1]["outcome"], "stopped")
                self.assertIn({"lost-port": "disappeared", "changed-head": "HEAD differs",
                               "existing-name": "already exists"}[name], screen)
                self.assertNotIn(PENDING, screen)
                if name == "existing-name":
                    self.assertEqual((self.run_dir / "u3-boot-01.txt").read_text(), "existing\n")
                if saved:
                    self.port = saved

    def test_boot_capture_attempts_are_bounded(self):
        self.reset("three-attempts", SLEEP, SLEEP, SLEEP, RESTORE)
        session = self.start("--segment-seconds", "1")
        self.flow(session, "boot")
        for _ in range(2):
            self.observe(session, "boot")
            session.read("Retry boot capture? (yes/no): ")
            session.send("yes")
        screen = self.finish(session, 3, shutdown=True)
        self.assertIn("Three boot capture attempts exhausted", screen)
        self.assertEqual(len(self.monitor_calls()), 3)  # a fourth attempt is never made
        self.assertEqual(sorted(p.name for p in self.run_dir.glob("u3-boot-*")),
                         [f"u3-boot-0{n}.txt" for n in (1, 2, 3)])
        self.assertEqual(len(self.events("retry")), 2)
        self.assertNotIn(PENDING, screen)
        # Declining the retry leaves the run unfinished.
        self.reset("declined", SLEEP)
        session = self.start("--segment-seconds", "1")
        self.flow(session, "boot")
        self.observe(session, "boot")
        session.read("Retry boot capture? (yes/no): ")
        session.send("no")
        self.assertIn("Incomplete boot analysis", self.finish(session, 1, shutdown=True))
        self.assertEqual(len(self.monitor_calls()), 1)

    def test_empty_missing_or_failed_boot_and_cycle_capture_stops(self):
        for name, data, env in (("boot-empty", [None], {}),
                                ("boot-missing", [RESTORE], {"CAPTURE_FAIL": "u3-boot-01:missing"}),
                                ("boot-exit3", [RESTORE], {"CAPTURE_FAIL": "u3-boot-01:status3"})):
            with self.subTest(name):
                self.reset(name, *data)
                session = self.start("--segment-seconds", "1", **env)
                self.flow(session, "boot")
                screen = self.finish(session, 3, shutdown=True)
                self.assertIn("failed or produced no output", screen)
                self.assertEqual(self.journal()[-1]["outcome"], "stopped")
                self.assertNotIn("Any heat", screen)
                self.assertNotIn("Retry boot", screen)
        self.reset("cycle-empty", *CAPTURES[:5], None)
        session = self.start("--segment-seconds", "1")
        self.flow(session, "cycle")
        screen = self.finish(session, 3, shutdown=True)
        self.assertIn("Capture cycle failed or produced no output", screen)
        self.assertNotIn(PENDING, screen)  # the servo supply is off during the cycle capture
        self.assertFalse(self.events("retry"))

    def test_incomplete_tap_capture_is_unfinished_never_retried_or_stopped(self):
        for name, data, early, env in (("tap-empty", [RESTORE, None], (), {}),
                                       ("tap-early", [RESTORE, UP + SLEEP], (2,), {}),
                                       ("tap-missing", [RESTORE, UP + SLEEP], (), {"CAPTURE_FAIL": "u3-t1-01:missing"})):
            with self.subTest(name):
                self.reset(name, *data, early=early)
                session = self.start("--segment-seconds", "1", **env)
                self.flow(session, "t1")
                screen = self.finish(session, 1, shutdown=True, answer="servo-power-off")
                self.assertIn("Tap capture t1 is empty, missing or incomplete", screen)
                self.assertIn("UNFINISHED", screen)
                self.assertNotIn("STOPPED", screen)
                self.assertNotIn("Retry", screen)
                self.assertFalse([r for r in self.events("observation") if r["segment"] == "t1"])
                self.assertLess(screen.index(PENDING), screen.index(SHUTDOWN))
                self.assertEqual(len(self.monitor_calls()), 1 if name == "tap-missing" else 2)
                self.assertFalse((self.run_dir / "u3-t1-02.txt").exists())
                self.assertFalse((self.run_dir / "u3-partial-01.txt").exists())
                journal = self.journal()
                self.assertEqual(journal[-1]["outcome"], "unfinished")
                self.assertEqual(journal[-2]["event"], "shutdown_confirmation")
                self.assertFalse(journal[-1]["servo_power_pending"])

    def test_hazard_answers_stop_but_record_only_answers_do_not(self):
        for segment, item in (("boot", "heat_or_smell"), ("boot", "buzzing"), ("boot", "motion"),
                              ("t1", "repeat"), ("t1", "reset")):
            with self.subTest(segment=segment, item=item):
                self.reset(f"hazard-{segment}-{item}")
                session = self.start("--segment-seconds", "1")
                self.flow(session, STAGES[STAGES.index(segment) + 1], yes=(segment, item))
                screen = self.finish(session, 3, shutdown=True)
                self.assertEqual(self.journal()[-1]["outcome"], "stopped")
                self.assertEqual(PENDING in screen, segment == "t1")
                self.assertEqual([r["answer"] for r in self.events("observation")][-1], "yes")
                self.assertNotIn("Retry", screen)
        self.reset("moved-on-switch-on")
        session = self.start("--segment-seconds", "1")
        self.flow(session, "servo1")
        session.read("Type 'servo-power-on' to confirm: ")
        session.send("servo-power-on")
        session.read("Did anything move after the external 5 V was switched on? (yes/no): ")
        session.send("yes")
        screen = self.finish(session, 3, shutdown=True)
        self.assertIn(PENDING, screen)
        self.assertEqual(len(self.monitor_calls()), 1)

    def test_log_stop_in_a_partial_ends_the_run_with_ordered_shutdown(self):
        for name, line in (("lock", "[lock] ドアを施錠しました\n"), ("repeat-boot", "[boot] 電池 87%\n"),
                           ("rom-reset", "rst:0xc (SW_CPU_RESET),boot:0x13 (SPI_FAST_FLASH_BOOT)\n")):
            with self.subTest(name):
                self.reset(name, RESTORE, UP + line + SLEEP)
                session = self.start("--segment-seconds", "1")
                self.flow(session, "t1")
                screen = self.finish(session, 3, shutdown=True)
                self.assertIn("STOP at line", screen)
                self.assertLess(screen.index(PENDING), screen.index(SHUTDOWN))
                self.assertFalse([r for r in self.events("observation") if r["segment"] == "t1"])
                self.assertEqual(self.events("analysis_done")[-1]["returncode"], 3)
                self.assertEqual(self.journal()[-1]["outcome"], "stopped")

    def test_unconfirmed_gates_around_servo_power(self):
        self.reset("servo-on-gate")
        session = self.start("--segment-seconds", "1")
        self.flow(session, "servo1")
        session.read("Type 'servo-power-on' to confirm: ")
        session.send("")
        screen = self.finish(session, 1, shutdown=True)
        self.assertNotIn(PENDING, screen)
        self.assertEqual(len(self.monitor_calls()), 1)
        self.reset("servo-off-gate")
        session = self.start("--segment-seconds", "1")
        self.flow(session, "cycle-gate")
        session.read("Type 'servo-power-off' to confirm: ")
        session.send("power-off")
        screen = self.finish(session, 1, shutdown=True)
        self.assertIn(PENDING, screen)
        self.assertNotIn("Port after replug", screen)
        self.assertTrue(self.journal()[-1]["servo_power_pending"])
        self.assertEqual(len(self.monitor_calls()), 5)

    def test_invalid_port_after_replug_is_refused_with_servo_off(self):
        self.reset("replug-refused")
        session = self.start("--segment-seconds", "1")
        self.flow(session, "cycle-gate")
        session.read("Type 'servo-power-off' to confirm: ")
        session.send("servo-power-off")
        session.read("Port after replug")
        session.send("/missing/port")
        screen = self.finish(session, 2)
        self.assertIn("PORT REFUSED", screen)
        self.assertNotIn(PENDING, screen)
        self.assertEqual(len(self.monitor_calls()), 5)
        self.assertEqual(self.events("port_refused")[-1]["step"], "b8")

    def test_incomplete_combined_log_is_unfinished_after_the_shutdown_gates(self):
        self.reset("incomplete-combined", *CAPTURES[:6], UP)
        session = self.start("--segment-seconds", "1")
        self.flow(session, None)
        screen = self.finish(session, 1)
        self.assertIn("INCOMPLETE U3 log sequence", screen)
        self.assertIn("UNFINISHED", screen)
        self.assertNotIn("u3_packet.py", screen)
        self.assertNotIn(SHUTDOWN, screen)
        self.assertEqual(self.journal()[-1]["outcome"], "unfinished")
        self.assertTrue((self.run_dir / "u3-combined-01.txt").exists())

    def test_changed_capture_hash_stops_before_the_combined_file(self):
        session = self.start("--segment-seconds", "1")
        self.flow(session, "servo2")
        with (self.run_dir / "u3-boot-01.txt").open("a") as saved:
            saved.write("tampered\n")
        self.flow(session, "finish", start="servo2")
        screen = self.finish(session, 3, shutdown=True)
        self.assertIn("SHA-256 changed", screen)
        self.assertIn(PENDING, screen)
        self.assertFalse((self.run_dir / "u3-combined-01.txt").exists())

    def test_interrupt_mid_capture_flushes_and_warns_about_servo_power(self):
        self.reset("interrupt-capture", early=(1,))  # the boot capture ends at once; only t1 runs long
        session = self.start("--segment-seconds", "60")
        self.flow(session, "t1")
        self.wait_for(self.calls.parent / "mon" / "2.pid")
        session.proc.send_signal(signal.SIGINT)
        screen = self.finish(session, 130)
        self.assertIn(PENDING, screen)
        self.assertIn(SHUTDOWN, screen)
        self.assertEqual([r["event"] for r in self.journal()[-3:]],
                         ["child_done", "capture_interrupted", "interrupted"])
        self.assertTrue(self.journal()[-1]["servo_power_pending"])
        self.assert_no_children_left("mon/2.pid")
        self.assertTrue((self.run_dir / "u3-t1-01.txt").exists())

    def test_interrupt_mid_upload_leaves_no_child_and_an_unknown_upload(self):
        self.reset("interrupt-upload")
        session = self.start("--segment-seconds", "1", HANG="upload")
        self.flow(session, "boot")
        self.wait_for(self.calls.parent / "upload-pid")
        session.proc.send_signal(signal.SIGTERM)
        screen = self.finish(session, 130)
        self.assertIn("Upload outcome unknown", screen)
        self.assertEqual(self.journal()[-1]["upload_unknown"], True)
        self.assertNotIn(PENDING, screen)
        self.assert_no_children_left("upload-pid")
        self.assertEqual(self.monitor_calls(), [])

    def test_resume_before_taps_rechecks_boot_without_repeating_upload_or_capture(self):
        session = self.start("--segment-seconds", "1")
        self.flow(session, "servo1")
        session.read("Type 'servo-power-on'")
        session.send("")
        self.finish(session, 1, shutdown=True)
        checklist = (self.run_dir / "stage-b-checklist-01.txt").read_bytes()
        boot = (self.run_dir / "u3-boot-01.txt").read_bytes()

        resumed = self.resume()
        self.flow(resumed, "upload")
        self.flow(resumed, None, start="servo1")
        self.finish(resumed, 0)
        self.assertEqual(len(self.events("upload_started")), 1)
        self.assertEqual(len(self.monitor_calls()), 7)
        self.assertEqual(len(self.events("analysis_rechecked")), 1)
        self.assertEqual(len(self.events("port_accepted")), 2)
        self.assertEqual((self.run_dir / "stage-b-checklist-01.txt").read_bytes(), checklist)
        self.assertEqual((self.run_dir / "u3-boot-01.txt").read_bytes(), boot)
        self.assert_journal_chain()

    def test_resume_unknown_upload_needs_one_explicit_retry(self):
        session = self.start(FAIL_UPLOAD="1")
        self.flow(session, "boot")
        self.finish(session, 1, shutdown=True)
        calls = self.calls.read_text()
        wrong_port = self.resume()
        self.answer_gates(wrong_port)
        wrong_port.send(str(self.port2))
        self.assertIn("does not match the previously typed port", self.finish(wrong_port, 2))
        resumed = self.resume()
        self.flow(resumed, "upload")
        self.assertIn("--allow-reupload b4", self.finish(resumed, 1, shutdown=True))
        self.assertEqual(self.calls.read_text(), calls)

        resumed = self.resume("--allow-reupload", "b4")
        self.flow(resumed, "upload")
        resumed.read("reason for re-uploading b4: ")
        resumed.send("  ")
        self.assertIn("nonempty, printable reason", self.finish(resumed, 2))
        self.assertEqual(len(self.events("upload_started")), 1)

        resumed = self.resume("--allow-reupload", "b4", FAIL_UPLOAD="1")
        self.flow(resumed, "upload")
        resumed.read("reason for re-uploading b4: ")
        resumed.send("USB connection checked")
        self.flow(resumed, "boot", start="upload")
        self.finish(resumed, 1, shutdown=True)
        self.assertEqual([r.get("reason") for r in self.events("upload_started")],
                         [None, "USB connection checked"])
        self.assertIn("limit", self.finish(self.resume("--allow-reupload", "b4"), 2))
        self.assertEqual(len(self.events("upload_started")), 2)

    def test_resume_during_taps_only_shuts_down_and_collects_notes(self):
        self.reset("resume-tap", early=(1,))
        session = self.start("--segment-seconds", "60")
        self.flow(session, "t1")
        self.wait_for(self.calls.parent / "mon" / "2.pid")
        session.proc.send_signal(signal.SIGINT)
        self.finish(session, 130)
        resumed = self.resume()
        self.flow(resumed, None, start="finish")
        screen = self.finish(resumed, 1)
        self.assertLess(screen.index(PENDING), screen.index("Type 'servo-power-off'"))
        self.assertNotIn("Type 'u2-pass'", screen)
        self.assertNotIn("u3_packet.py", screen)
        self.assertEqual(len(self.monitor_calls()), 2)

    def test_resume_after_all_taps_reanalyzes_existing_combined_file(self):
        self.reset("resume-after-taps", early=(1, 6))
        session = self.start("--segment-seconds", "1")
        self.flow(session, "finish")
        session.read("Type 'servo-power-off' to confirm: ")
        session.send("")
        self.finish(session, 1, shutdown=True)
        path = self.run_dir / "u3-combined-01.txt"
        before = path.stat().st_mtime_ns, path.read_bytes()
        resumed = self.resume()
        self.flow(resumed, None, start="finish")
        screen = self.finish(resumed, 0)
        self.assertIn("u3_packet.py", screen)
        self.assertNotIn("Type 'u2-pass'", screen)
        self.assertEqual((path.stat().st_mtime_ns, path.read_bytes()), before)
        self.assertEqual(len(self.events("combined_saved")), 1)
        self.assertEqual(len(self.monitor_calls()), 7)
        self.assertEqual([r["name"] for r in self.events("analysis_rechecked")],
                         ["boot", "cycle", "partial", "partial", "partial", "partial", "combined"])

        # Simulate a crash after the combined file was synced but before its completion record.
        journal = self.run_dir / "journal.jsonl"
        prepared = self.events("combined_prepared")[0]["seq"]
        journal.write_bytes(b"".join(journal.read_bytes().splitlines(keepends=True)[:prepared]))
        resumed = self.resume()
        self.flow(resumed, None, start="finish")
        self.assertIn("u3_packet.py", self.finish(resumed, 0))
        self.assertEqual((path.stat().st_mtime_ns, path.read_bytes()), before)
        self.assertEqual(len(self.events("combined_saved")), 1)
        self.assertEqual(len(self.monitor_calls()), 7)
        self.assert_journal_chain()

    def test_resume_keeps_a_previous_stop_even_if_shutdown_was_interrupted(self):
        session = self.start("--segment-seconds", "1")
        self.flow(session, "servo1", yes=("boot", "heat_or_smell"))
        session.read("Type 'servo-power-off' to record shutdown")
        session.proc.send_signal(signal.SIGINT)
        self.finish(session, 130)
        calls = self.calls.read_text()
        resumed = self.resume()
        for gate in ("servo-power-off", "power-down"):
            resumed.read(f"Type '{gate}' to confirm: ")
            resumed.send(gate)
        screen = self.finish(resumed, 3)
        self.assertIn("Previous STOP", screen)
        self.assertNotIn("Supply used:", screen)
        self.assertEqual(self.calls.read_text(), calls)

    def test_resume_rejects_changed_commit_capture_and_analyzer_result(self):
        restore_tool = self.tools / "restore_log.py"
        restore_tool.write_text("import os\nif os.getenv('DIFFERENT_ANALYSIS'):\n    raise SystemExit(1)\n"
                                + restore_tool.read_text())
        self.commit_fixture()
        for change, message in (("hash", "SHA-256 changed"), ("analyzer", "Analyzer result changed"),
                                ("head", "HEAD differs")):
            with self.subTest(change=change):
                self.reset(change, RESTORE, early=(1,))
                session = self.start("--segment-seconds", "1")
                self.flow(session, "servo1")
                session.read("Type 'servo-power-on'")
                session.send("")
                self.finish(session, 1, shutdown=True)
                if change == "hash":
                    (self.run_dir / "u3-boot-01.txt").write_text("changed\n")
                if change == "head":
                    self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                             "commit", "--allow-empty", "-qm", "different HEAD")
                env = {"DIFFERENT_ANALYSIS": "1"} if change == "analyzer" else {}
                screen = self.finish(self.resume(**env), 3, shutdown=True)
                self.assertIn(message, screen)
                self.assertNotIn("Type 'u2-pass'", screen)
                self.assertEqual(len(self.monitor_calls()), 1)
                if change == "analyzer":
                    journal = self.run_dir / "journal.jsonl"
                    checked = self.events("analysis_rechecked")[-1]["seq"]
                    journal.write_bytes(b"".join(journal.read_bytes().splitlines(keepends=True)[:checked]))
                    resumed = self.resume()
                    for gate in ("servo-power-off", "power-down"):
                        resumed.read(f"Type '{gate}' to confirm: ")
                        resumed.send(gate)
                    self.assertIn("Previous STOP", self.finish(resumed, 3))

    def test_resume_rejects_bad_journal_records_and_repairs_only_the_torn_tail(self):
        for kind in ("nonfinal", "checksum", "sequence", "torn", "newline"):
            with self.subTest(kind=kind):
                self.reset(kind)
                session = self.start()
                self.answer_gates(session, stop="u2-pass")
                self.finish(session, 1, shutdown=True)
                path = self.run_dir / "journal.jsonl"
                data = path.read_bytes()
                updates = {"nonfinal": b"{broken\n" + data,
                           "checksum": data.replace(b'"event": "run_end"', b'"event": "changed"'),
                           "sequence": data.replace(b'"seq": 2,', b'"seq": 0,'),
                           "torn": data + b'{"seq":', "newline": data.rstrip(b"\n")}
                path.write_bytes(updates[kind])
                calls = self.calls.read_text()
                resumed = self.resume()
                if kind in ("torn", "newline"):
                    self.answer_gates(resumed, stop="u2-pass")
                    self.assertIn("torn final", self.finish(resumed, 1, shutdown=True))
                    self.assert_journal_chain()
                else:
                    self.assertIn("STOPPED", self.finish(resumed, 3))
                    self.assertEqual(path.read_bytes(), updates[kind])
                self.assertEqual(self.calls.read_text(), calls)

    def test_resume_hard_kill_requires_stale_lock_consent_and_power_off_before_gates(self):
        session = self.start()
        session.read("Type 'u2-pass'")
        self.assertIn("REFUSED", self.finish(self.resume(), 2, locked=True))
        session.proc.kill()
        session.proc.wait(timeout=2)
        lock = self.run_dir / "run.lock"
        lock_before = lock.read_bytes()
        resumed = self.resume()
        resumed.read("Remove stale lock? (yes/no): ")
        resumed.send("no")
        self.finish(resumed, 2, locked=True)
        self.assertEqual(lock.read_bytes(), lock_before)
        resumed = self.resume()
        resumed.read("Remove stale lock? (yes/no): ")
        resumed.send("yes")
        resumed.read("Type 'servo-power-off' to confirm: ")
        resumed.send("servo-power-off")
        self.answer_gates(resumed, stop="u2-pass")
        self.assertIn(PENDING, self.finish(resumed, 1, shutdown=True))
        self.assertFalse(self.journal()[-1]["servo_power_pending"])

    def rehearse(self, session):
        self.flow(session, "boot")
        for index, gate in enumerate(("servo-power-on", "servo-power-off", "servo-power-on", "servo-power-off",
                                      "power-down")):
            session.read(f"Type '{gate}' to confirm: ")
            session.send(gate)
            if index == 1:
                session.read("Port after replug")
                session.send(str(self.port2))
        return self.finish(session, 0)

    def test_dry_run_builds_and_exercises_gates_without_real_results(self):
        screen = self.rehearse(self.start("--dry-run", BENCH_DRY_RUN="0"))
        self.assertIn("No upload, capture or physical result", screen)
        self.assertNotIn("u3_packet.py", screen)
        self.assertNotIn(PENDING, screen)
        self.assertEqual(self.calls.read_text().splitlines()[0:3], ["version", "core list", "lib list"])
        self.assertEqual([line.split()[0] for line in self.calls.read_text().splitlines()],
                         ["version", "core", "lib", "compile"])
        self.assertTrue(self.events("rehearsal_done"))
        self.assertFalse(self.events("upload_started", "capture_started", "observation"))
        self.assertFalse(list(self.run_dir.glob("*.txt")))
        before = self.journal()
        self.assertIn("cannot be interchanged", self.finish(self.resume(), 2))
        self.assertEqual(self.journal(), before)
        self.assertIn("No upload, capture or physical result", self.rehearse(self.resume("--dry-run")))
        self.assertEqual(len(self.events("rehearsal_done")), 2)
        self.assertFalse(self.events("upload_started", "capture_started"))
        self.assert_journal_chain()

        self.reset("real-as-rehearsal")
        session = self.start()
        self.answer_gates(session, stop="u2-pass")
        self.finish(session, 1, shutdown=True)
        before = self.journal()
        self.assertIn("cannot be interchanged", self.finish(self.resume("--dry-run"), 2))
        self.assertEqual(self.journal(), before)

    def test_concatenate_is_exclusive_verified_and_repairs_only_the_copy(self):
        spec = importlib.util.spec_from_file_location("stage_b_under_test", HERE / "stage_b_run.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        unterminated, terminated, empty = (self.tmp / n for n in ("a.txt", "b.txt", "c.txt"))
        unterminated.write_bytes(b"one")
        terminated.write_bytes(b"two\n")
        empty.write_bytes(b"")
        sources = [(p, hashlib.sha256(p.read_bytes()).hexdigest()) for p in (unterminated, terminated, empty)]
        digest = module.concatenate(self.tmp, "out.txt", sources)
        self.assertEqual((self.tmp / "out.txt").read_bytes(), b"one\ntwo\n")
        self.assertEqual(digest, hashlib.sha256(b"one\ntwo\n").hexdigest())
        self.assertEqual(unterminated.read_bytes(), b"one")  # the original keeps its missing newline
        with self.assertRaises(FileExistsError):
            module.concatenate(self.tmp, "out.txt", sources)
        self.assertEqual((self.tmp / "out.txt").read_bytes(), b"one\ntwo\n")
        with self.assertRaises(module.Halt) as raised:
            module.concatenate(self.tmp, "bad.txt", [(terminated, "0" * 64)])
        self.assertEqual(raised.exception.status, 3)
        self.assertFalse((self.tmp / "bad.txt").exists())


if __name__ == "__main__":
    unittest.main()
