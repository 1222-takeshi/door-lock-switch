"""Synthetic tests for the Stage A runner through a pseudo-terminal.

They use a temporary checkout and toolchain, a stub arduino-cli, and a plain file or FIFO as the port.
"""

import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
TOOL = HERE / "stage_a_run.py"
ITEMS = ("photo", "board", "gpio35-gnd", "no-servo")
PENDING = "BOARD MAY STILL CARRY THE 60 s BUILD"
BOOT = "[boot] 電池 87%\n"
SLEEP = "[sleep] deep sleep へ移行します\n"
TIMER = "[timer] 電池 87% / 十分\n"
RESTORE = BOOT + SLEEP
U2 = RESTORE + (TIMER + "[lock] ドアが開いているため施錠しません\n" + SLEEP) * 2
sys.dont_write_bytecode = True


def controlling_terminal():
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Session:
    """The runner on a pseudo-terminal. send() answers prompts; finish() returns (exit code, screen text)."""

    def __init__(self, test, *args, env_extra=None):
        master, slave = pty.openpty()
        env = dict(test.env, **(env_extra or {}))
        self.proc = subprocess.Popen([sys.executable, "-I", str(test.tools / "stage_a_run.py"), *args], stdin=slave,
                                     stdout=slave, stderr=slave, env=env, cwd=test.tmp, preexec_fn=controlling_terminal)
        os.close(slave)
        self.master, self.text, self.cursor = master, "", 0
        self.addcleanup = test.addCleanup(self.kill)

    def read(self, until=None, timeout=15):
        end = time.time() + timeout
        while time.time() < end and (until is None or until not in self.text[self.cursor:]):
            if select.select([self.master], [], [], 0.1)[0]:
                try:
                    data = os.read(self.master, 4096)
                except OSError:
                    break
                if not data:
                    break
                self.text += data.decode(errors="replace")
            elif until is None and self.proc.poll() is not None:
                break
        return self.text

    def expect(self, prompt):
        self.read(prompt)
        assert prompt in self.text[self.cursor:], f"no {prompt!r} in {self.text!r}"
        self.cursor = self.text.index(prompt, self.cursor) + len(prompt)

    def send(self, line):
        os.write(self.master, line.encode() + b"\n")

    def finish(self):
        self.read()
        self.proc.wait(timeout=5)
        return self.proc.returncode, self.text

    def kill(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        try:
            os.close(self.master)
        except OSError:
            pass


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.tools, self.bin, self.home = (self.repo / "tools", self.tmp / "bin", self.tmp / "home")
        for d in (self.tools, self.bin, self.home):
            d.mkdir()
        for name in ("stage_a_run.py", "bench_runner.py", "stage_a_checklist.py", "preflight.py", "bench.sh",
                     "serial_capture.py", "bench_log.py", "restore_log.py"):
            shutil.copy(HERE / name, self.tools)
        self.fixture(self.repo / "firmware/door_lock.ino", "// TIMER_WAKEUP_US = 6ULL * 3600ULL * 1000000ULL;\n")
        for name in ("firmware/battery_estimator.h", "firmware/light_press.h",
                     "tools/light_servo_bench/light_servo_bench.ino"):
            self.fixture(self.repo / name, "// synthetic fixture\n")
        self.fixture(self.home / "data/packages/esp32/hardware/esp32/4.0.0/platform.txt", "")
        self.fixture(self.home / "user/libraries/ESP32Servo/library.properties", "name=ESP32Servo\nversion=3.2.1\n")
        stub = self.bin / "arduino-cli"
        stub.write_text(f"#!{sys.executable}\n" + """\
import os
from pathlib import Path
import subprocess
import sys
import time

home = Path(os.environ["HOME"])
args = sys.argv[1:]
with (home / "stub-calls").open("a") as calls:
    print(" ".join(args[:2]), file=calls)

if (args[0] == "version" and os.environ.get("HANG") == "doctor"
        or args[0] == "compile" and os.environ.get("HANG") == "u1"
        or args[0] in ("upload", "monitor") and os.environ.get("HANG") == args[0]):
    grandchild = subprocess.Popen([sys.executable, "-c", '''
import os, signal, time
from pathlib import Path
signal.signal(signal.SIGINT, signal.SIG_IGN)
signal.signal(signal.SIGTERM, signal.SIG_IGN)
path = Path(os.environ["HOME"]) / "grandchild"
ready = path.with_suffix(".tmp")
ready.write_text(f"{os.getpgrp()} {os.getppid()} {os.getpid()}")
ready.replace(path)
time.sleep(20)
'''])
    grandchild.wait()
elif args == ["version"]:
    print("synthetic version")
elif args == ["core", "list"]:
    if os.environ.get("FAIL") != "doctor":
        print("esp32:esp32 4.0.0")
elif args == ["lib", "list"]:
    print("ESP32Servo 3.2.1")
    if "UNLINK_PORT" in os.environ:
        Path(os.environ["UNLINK_PORT"]).unlink()
elif args[0] == "compile":
    sys.exit(int(os.environ.get("FAIL") == "u1"))
elif args[0] == "upload":
    assert os.isatty(0)
    sys.exit(int(os.environ.get("FAIL") == "upload"))
elif args[0] == "monitor":
    n = (home / "stub-calls").read_text().count("monitor -p")
    print((home / str(n)).read_text(), end="", flush=True)
    if "WAIT" in os.environ:
        (home / "waiting").touch()
        time.sleep(10)
else:
    sys.exit(f"unexpected arduino-cli command: {args}")
""")
        stub.chmod(0o755)
        build_tmp = self.tmp / "build-tmp"
        build_tmp.mkdir()
        self.env = dict(HOME=str(self.home), PATH=f"{self.bin}:/usr/bin:/bin", TMPDIR=str(build_tmp),
                        ARDUINO_DIRECTORIES_DATA=str(self.home / "data"), ARDUINO_DIRECTORIES_USER=str(self.home / "user"))
        git = ["git", "-C", str(self.repo)]
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture"]):
            subprocess.run(git + args, env=self.env, check=True, timeout=15)
        self.port = self.tmp / "tty FAKE0"
        self.port.write_text("not a device\n")
        self.run_dir = self.tmp / "run1"
        self.snapshot = self.files(self.repo)

    @staticmethod
    def fixture(path, text):
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text)

    @staticmethod
    def files(root):
        return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
                if p.is_file() and ".git" not in p.relative_to(root).parts}

    def assert_untouched(self, calls=()):
        self.assertEqual(self.snapshot, self.files(self.repo), "checkout files changed")
        log = self.home / "stub-calls"
        self.assertEqual(log.read_text().splitlines() if log.exists() else [], list(calls))

    def journal(self):
        lines = (self.run_dir / "journal.jsonl").read_text().splitlines()
        records = [json.loads(line) for line in lines]
        self.assertEqual([r["seq"] for r in records], list(range(1, len(records) + 1)))
        return records

    def events(self):
        return [(r["event"], r.get("outcome") or r.get("item") or r.get("reason")) for r in self.journal()]

    def start(self, *extra, **kw):
        return Session(self, "--run-dir", str(self.run_dir), *extra, **kw)

    def confirm_all(self, s, upto=len(ITEMS)):
        for item in ITEMS[:upto]:
            s.expect(f"Type '{item}'")
            s.send(item)

    def at_port(self, s):
        self.confirm_all(s)
        s.expect("Port: ")

    def with_port(self, port=None, **kwargs):
        session = self.start(**kwargs)
        self.at_port(session)
        session.send(str(port or self.port))
        return session

    def child_results(self):
        return [(r["step"], r["returncode"]) for r in self.journal() if r["event"] == "child_done"]

    def check_calls(self, *expected):
        starts = [r for r in self.journal() if r["event"] == "child_started"]
        self.assertEqual([(r["step"], r["argv"]) for r in starts], list(expected))

    def checklist_call(self, port=None):
        argv = [sys.executable, str(self.tools / "stage_a_checklist.py")]
        for item in ITEMS:
            argv.extend(["--confirm", item])
        return "s0", argv + ["--port", str(port or self.port)]

    def bench_call(self, command):
        return "s1", [str(self.tools / "bench.sh"), command]

    # TTY refusal

    def test_no_tty_refused_before_anything(self):
        args = [sys.executable, "-I", str(self.tools / "stage_a_run.py"), "--run-dir", str(self.run_dir)]
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        for name, stdin, stdout in (("both piped", subprocess.PIPE, subprocess.PIPE), ("stdin piped", subprocess.PIPE, slave),
                                    ("stdout piped", slave, subprocess.PIPE), ("devnull", subprocess.DEVNULL, subprocess.DEVNULL)):
            with self.subTest(name):
                if stdin is subprocess.PIPE:
                    r = subprocess.run(args, input=b"photo\nboard\n", stdout=stdout, stderr=subprocess.PIPE, env=self.env, timeout=15)
                else:
                    r = subprocess.run(args, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE, env=self.env, timeout=15)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn(b"must be a terminal", r.stderr)
                self.assertFalse(self.run_dir.exists(), "refusal must not create the run directory")
        self.assert_untouched()

    # run directory

    def test_existing_or_unusable_run_dir_refused_and_left_alone(self):
        (self.tmp / "dirs").mkdir()
        keep = self.tmp / "dirs" / "keep.txt"
        keep.write_text("old")
        cases = {"existing empty": self.tmp / "empty", "existing with files": self.tmp / "dirs",
                 "existing file": keep, "missing parent": self.tmp / "no" / "such" / "run"}
        (self.tmp / "empty").mkdir()
        for name, path in cases.items():
            with self.subTest(name):
                s = Session(self, "--run-dir", str(path))
                code, text = s.finish()
                self.assertEqual(code, 2, text)
                self.assertNotIn("Type 'photo'", text)
        self.assertEqual(sorted(p.name for p in (self.tmp / "dirs").iterdir()), ["keep.txt"])
        self.assertEqual(keep.read_text(), "old")
        self.assertEqual(list((self.tmp / "empty").iterdir()), [])
        self.assertFalse((self.tmp / "no").exists())
        self.assert_untouched()

    def test_run_dir_is_required_and_there_is_no_port_flag(self):
        run = ("--run-dir", str(self.run_dir))
        for args in ((), (*run, "--port", str(self.port)), (*run, "--resume", "x"),
                     (*run, "--allow-reupload", "s3"), (*run, "--allow-reupload", "s2")):
            with self.subTest(args=args):
                code, text = Session(self, *args).finish()
                self.assertEqual(code, 2, text)
                self.assertFalse(self.run_dir.exists())

    def test_bench_dry_run_in_environment_is_refused(self):
        code, screen = self.start(env_extra={"BENCH_DRY_RUN": "1"}).finish()
        self.assertEqual(code, 2, screen)
        self.assertIn("BENCH_DRY_RUN", screen)
        self.assertFalse(self.run_dir.exists())
        self.assert_untouched()

    def test_missing_checklist_refuses_before_prompting(self):
        (self.tools / "stage_a_checklist.py").unlink()
        code, screen = self.start().finish()
        self.assertEqual(code, 2, screen)
        self.assertIn("cannot load checklist confirmations", screen)
        self.assertFalse(self.run_dir.exists())

    # confirmations

    def test_confirmation_wording_comes_from_the_checklist(self):
        checklist = load(HERE / "stage_a_checklist.py", "chk")
        s = self.start()
        self.confirm_all(s)
        s.expect("Port: ")
        for text in checklist.CONFIRMATIONS.values():
            self.assertIn(text, s.text)
        s.send("")
        s.finish()

    def test_each_confirmation_is_needed_and_typed_exactly(self):
        for index, item in enumerate(ITEMS):
            for answer in ("", "yes", "y", item.upper(), f" {item}", f"{item} ", "photo" if item != "photo" else "board"):
                with self.subTest(item=item, answer=answer):
                    shutil.rmtree(self.run_dir, ignore_errors=True)
                    s = self.start()
                    self.confirm_all(s, index)
                    s.expect(f"Type '{item}'")
                    s.send(answer)
                    code, text = s.finish()
                    self.assertEqual(code, 1, text)
                    self.assertIn(f"NOT CONFIRMED: {item}", text)
                    self.assertNotIn("Port: ", text)
                    expected = [("run_start", None)] + [("confirmation", i) for i in ITEMS[:index + 1]] + [("run_end", "unconfirmed")]
                    self.assertEqual(self.events(), expected)
                    self.assertFalse(self.journal()[index + 1]["confirmed"])
                    self.assertFalse((self.run_dir / "run.lock").exists())
        self.assert_untouched()

    def test_end_of_input_at_a_confirmation_is_unconfirmed(self):
        s = self.start()
        s.expect("Type 'photo'")
        os.write(s.master, b"\x04")
        code, text = s.finish()
        self.assertEqual(code, 1, text)
        self.assertEqual(self.events()[-1], ("run_end", "unconfirmed"))

    # port

    def test_port_refusals_run_nothing(self):
        (self.tmp / "dir with space ").mkdir()
        bad = {"empty": "", "placeholder": "PORT", "placeholder lowercase": "port", "option": "-x", "option path": "--help",
               "missing": str(self.tmp / "nope"), "control": "/dev/tty\x16\x09X", "surrounding space": f" {self.port}",
               "trailing space": f"{self.port} ", "relative missing": "ttyFAKE-missing"}
        for name, typed in bad.items():
            with self.subTest(name):
                shutil.rmtree(self.run_dir, ignore_errors=True)
                s = self.start()
                self.at_port(s)
                s.send(typed)
                code, text = s.finish()
                self.assertEqual(code, 2, text)
                self.assertIn("PORT REFUSED", text)
                self.assertEqual(self.events()[-2:], [("port_refused", self.journal()[-2]["reason"]), ("run_end", "refused")])
                self.assertNotIn("port_accepted", (self.run_dir / "journal.jsonl").read_text())
                self.assertNotIn("UNFINISHED: preflight", text)
        self.assert_untouched()

    def test_end_of_input_at_port_is_refused(self):
        s = self.start()
        self.at_port(s)
        os.write(s.master, b"\x04")
        code, text = s.finish()
        self.assertEqual(code, 2, text)
        self.assertEqual(self.events()[-2:], [("port_refused", "no input"), ("run_end", "refused")])

    def test_nothing_selects_a_port_for_the_operator(self):
        # A PORT variable and a lone candidate file are information at most; the typed name decides.
        dev = self.tmp / "dev"
        dev.mkdir()
        (dev / "ttyUSB0").write_text("")
        s = self.start(env_extra={"PORT": str(self.port), "BENCH_PORT": str(self.port)})
        self.confirm_all(s)
        s.expect("Port: ")
        s.send("")
        code, text = s.finish()
        self.assertEqual(code, 2, text)
        self.assertNotIn("port_accepted", (self.run_dir / "journal.jsonl").read_text())

    def test_retype_mismatch_refused_after_checks(self):
        fifo = self.tmp / "ttyFIFO"
        os.mkfifo(fifo)  # Opening it with no peer would block or fail, so a hang or error shows an open.
        for port in (self.port, fifo):
            with self.subTest(port=port.name):
                shutil.rmtree(self.run_dir, ignore_errors=True)
                calls = self.home / "stub-calls"
                calls.unlink(missing_ok=True)
                s = self.with_port(port)
                s.expect("s2: Retype")
                s.send(str(fifo if port == self.port else self.port))
                code, text = s.finish()
                self.assertEqual(code, 2, text)
                self.assertNotIn(PENDING, text)
                self.assertLess(text.index("RESULT: READY"), text.index("doctor: OK"))
                self.assertLess(text.index("doctor: OK"), text.index("U1: both sketches compile"))
                self.check_calls(self.checklist_call(port), self.bench_call("doctor"), self.bench_call("u1"))
                self.assertEqual(self.child_results(), [("s0", 0), ("s1", 0), ("s1", 0)])
                self.assertEqual([r["step"] for r in self.journal() if r["event"] == "step_done"], ["s0", "s1"])
                self.assertEqual(self.events()[-1], ("run_end", "refused"))
                self.assertEqual(next(r["port"] for r in self.journal() if r["event"] == "port_accepted"), str(port))
                self.assertEqual(sorted(p.name for p in self.run_dir.iterdir()), ["journal.jsonl"])
                self.assert_untouched(["version", "core list", "lib list"] * 2 + ["compile --fqbn"] * 2)
        self.assertEqual(self.port.read_text(), "not a device\n")

    def test_checklist_findings_stop_before_doctor(self):
        (self.repo / "dirty").touch()
        code, screen = self.with_port().finish()
        self.assertEqual(code, 3, screen)
        self.assertIn("worktree is dirty", screen)
        self.check_calls(self.checklist_call())
        self.assertEqual(self.child_results(), [("s0", 1)])
        self.assertEqual(self.events()[-1], ("run_end", "stopped"))
        self.assertFalse((self.home / "stub-calls").exists())

    def test_checklist_exit_two_refuses_before_doctor(self):
        checklist = self.tools / "stage_a_checklist.py"
        checklist.write_text(checklist.read_text().replace("sys.exit(main())", "sys.exit(2)"))
        code, screen = self.with_port().finish()
        self.assertEqual(code, 2, screen)
        self.check_calls(self.checklist_call())
        self.assertEqual(self.child_results(), [("s0", 2)])
        self.assertFalse((self.home / "stub-calls").exists())

    def test_bench_failure_stops_at_the_failed_command(self):
        for command in ("doctor", "u1"):
            with self.subTest(command=command):
                self.run_dir = self.tmp / command
                code, screen = self.with_port(env_extra={"FAIL": command}).finish()
                self.assertEqual(code, 3, screen)
                expected = [self.checklist_call(), self.bench_call("doctor")]
                results = [("s0", 0), ("s1", 1)]
                if command == "u1":
                    expected.append(self.bench_call("u1"))
                    results.insert(1, ("s1", 0))
                self.check_calls(*expected)
                self.assertEqual(self.child_results(), results)
                self.assertEqual([r["step"] for r in self.journal() if r["event"] == "step_done"], ["s0"])
                self.assertEqual(self.events()[-1], ("run_end", "stopped"))

    def test_missing_executable_refuses(self):
        (self.tools / "bench.sh").chmod(0o644)
        # Do not let git's executable-bit check short-circuit the spawn error under test.
        subprocess.run(["git", "-C", str(self.repo), "config", "core.filemode", "false"], env=self.env, check=True)
        code, screen = self.with_port().finish()
        self.assertEqual(code, 2, screen)
        self.check_calls(self.checklist_call(), self.bench_call("doctor"))
        self.assertEqual(self.child_results(), [("s0", 0)])
        self.assertIn("child_launch_failed", [r["event"] for r in self.journal()])
        self.assertFalse((self.home / "stub-calls").exists())

    def test_port_disappearing_during_doctor_stops_before_u1(self):
        code, screen = self.with_port(env_extra={"UNLINK_PORT": str(self.port)}).finish()
        self.assertEqual(code, 3, screen)
        self.assertIn("disappeared", screen)
        self.check_calls(self.checklist_call(), self.bench_call("doctor"))
        self.assertEqual(self.child_results(), [("s0", 0), ("s1", 0)])
        self.assertEqual(self.events()[-2:], [("port_lost", None), ("run_end", "stopped")])

    # Upload, capture and observation

    def records(self, event):
        return [r for r in self.journal() if r["event"] == event]

    def upload(self, s, step="s2", answer="UPLOAD", rehearsal=False):
        s.expect(f"{step}: Retype")
        s.send(str(self.port))
        s.expect("Type UPLOAD to continue")
        if not rehearsal:
            self.assertTrue(self.records("upload_started")[-1]["restore_pending"])
        s.send(answer)

    def observe(self, s, u2=True, stop=None):
        for prompt in ("heat or smell", "buzzing", "moving", "LED"):
            s.expect(prompt)
            if stop == prompt:
                s.send("yes")
                return
            s.send("no")
        if u2:
            s.expect("interval")
            s.send("60.2 s")

    def captures(self, *logs, extra=(), **env):
        (self.home / "stub-calls").unlink(missing_ok=True)
        for i, log in enumerate(logs, 1):
            (self.home / str(i)).write_text(log)
        s = self.start(*extra, env_extra={"FQBN": "test:esp32:board", **env})
        self.at_port(s)
        s.send(str(self.port))
        self.upload(s)
        return s

    def assert_pending(self, s, status):
        code, screen = s.finish()
        self.assertEqual(code, status, screen)
        self.assertIn(PENDING, screen)
        self.assertTrue(self.journal()[-1]["restore_pending"])
        self.assertFalse((self.run_dir / "run.lock").exists())
        if status == 3:
            self.assertIn("STOPPED", screen)
        if status == 3 or self.events()[-1][1] == "unknown_upload":
            self.assertIn("switch off any servo power, unplug USB, disconnect external power and report", screen)

    def test_complete_with_retries_uses_actual_files_and_hashes(self):
        self.run_dir = self.tmp / "run with space"
        s = self.captures(BOOT, U2, BOOT, RESTORE, extra=("--u2-seconds", "10", "--restore-seconds", "5"))
        for step in ("s3", "s5"):
            if step == "s5":
                self.upload(s, "s4")
            self.observe(s, step == "s3")
            s.expect("Retry")
            s.send("yes")
            self.observe(s, step == "s3")
        code, screen = s.finish()
        self.assertEqual(code, 0, screen)
        self.assertNotIn(PENDING, screen)
        self.assertIn("EN/reset", screen)
        self.assertIn("FQBN=test:esp32:board", screen)
        self.assertIn("Serial evidence only", screen)
        self.assertIn(f"python3 tools/u2_packet.py meta.json '{self.run_dir}/u2-capture-02.txt' "
                      f"'{self.run_dir}/restore-capture-02.txt'", screen)
        self.assertEqual([r["step"] for r in self.records("step_done")], [f"s{i}" for i in range(6)])
        self.assertFalse(self.journal()[-1]["restore_pending"])
        self.assertEqual([r["returncode"] for r in self.records("upload_done")], [0, 0])
        self.assertEqual([r["argv"][1:] for r in self.records("upload_started")],
                         [["u2", str(self.port)], ["flash-main", str(self.port)]])
        self.assertEqual([r["returncode"] for r in self.records("capture_done")], [1]*4)
        self.assertEqual([r["returncode"] for r in self.records("analysis_done")], [1, 0, 1, 0])
        self.assertEqual([r["answer"] for r in self.records("observation")],
                         (["no"] * 4 + ["60.2 s"]) * 2 + ["no"] * 8)
        captures = [r["argv"] for r in self.records("child_started") if "serial_capture.py" in r["argv"][1]]
        self.assertEqual([argv[argv.index("--seconds") + 1] for argv in captures], ["10", "10", "5", "5"])
        self.assertTrue(all("--reset" in argv for argv in captures))
        self.assertEqual([r["path"] for r in self.records("capture_started")],
                         [r["path"] for r in self.records("capture_done")])
        for record in self.records("capture_done"):
            path = Path(record["path"])
            self.assertEqual(path.parent, self.run_dir)
            self.assertEqual(record["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertIn(record["sha256"], screen)
        self.assert_untouched(["version", "core list", "lib list"] * 2 + ["compile --fqbn"] * 2
                              + ["compile --fqbn", "upload -p", "monitor -p", "monitor -p"] * 2)

    def test_full_duration_with_restore_observation_stop(self):
        s = self.captures(U2, RESTORE, extra=("--u2-seconds", "1", "--restore-seconds", "1"), WAIT="1")
        self.observe(s)
        self.upload(s, "s4")
        self.observe(s, u2=False, stop="moving")
        self.assert_pending(s, 3)
        self.assertEqual([r["returncode"] for r in self.records("capture_done")], [0, 0])
        self.assertEqual([r["returncode"] for r in self.records("analysis_done")], [0, 0])
        self.assertNotIn("u2_packet.py", s.text)

    def test_capture_exit_two_stops_analyzer_exit_two_refuses(self):
        for tool, status in (("serial_capture.py", 3), ("bench_log.py", 2)):
            self.run_dir = self.tmp / tool
            s = self.with_port()
            s.expect("s2: Retype")
            (self.home / "1").write_text(U2)
            script = self.tools / tool
            script.write_text("raise SystemExit(2)\n")
            s.send(str(self.port))
            s.expect("Type UPLOAD")
            s.send("UPLOAD")
            self.assert_pending(s, status)
            self.assertEqual(self.child_results()[-1], ("s3", 2))
            self.assertFalse(self.records("observation"))
            shutil.copy(HERE / tool, script)

    def test_duration_limits(self):
        for flag, value in (("--u2-seconds", "181"), ("--restore-seconds", "31"), ("--u2-seconds", "601"),
                            ("--restore-seconds", "0"), ("--u2-seconds", "nan"), ("--u2-seconds", "-1")):
            self.assertEqual(self.start(flag, value).finish()[0], 2)
            self.assertFalse(self.run_dir.exists())

    def test_cancel_or_failure_is_unknown_no_retry(self):
        for answer in ("no", "UPLOAD"):
            self.run_dir = self.tmp / answer
            s = self.with_port(env_extra={"FAIL": "upload"})
            self.upload(s, answer=answer)
            self.assert_pending(s, 1)
            self.assertEqual(self.events()[-1], ("run_end", "unknown_upload"))
            self.assertEqual(self.records("upload_done")[0]["returncode"], 1)
            self.assertEqual((self.home / "stub-calls").read_text().count("upload -p"), int(answer == "UPLOAD"))
            self.assertFalse(self.records("capture_started"))

    def test_s4_retype_cancel_and_lost_port(self):
        for case, code in (("mismatch", 2), ("cancel", 1), ("lost", 3)):
            self.run_dir = self.tmp / case
            s = self.captures(U2)
            self.observe(s)
            if case == "cancel":
                self.upload(s, "s4", "cancel")
            else:
                s.expect("s4: Retype")
                if case == "lost":
                    self.port.unlink()
                s.send(str(self.tmp if case == "mismatch" else self.port))
            self.assert_pending(s, code)
            self.assertEqual(len(self.records("upload_started")), 2 if case == "cancel" else 1)
            self.assertEqual(len(self.records("capture_started")), 1)

    def test_stop_from_early_capture_or_empty_file(self):
        for i, log in enumerate(("[lock] unexpected", BOOT * 2, "Brownout detector was triggered", "")):
            self.run_dir = self.tmp / f"log{i}"
            self.assert_pending(self.captures(log), 3)
            self.assertEqual(len(self.records("capture_started")), 1)
            self.assertEqual(len(self.records("upload_started")), 1)
            if log:
                self.assertEqual(self.records("analysis_done")[0]["returncode"], 3)

    def test_restore_stop_and_default_durations(self):
        s = self.captures(U2, RESTORE + TIMER)
        self.observe(s)
        self.upload(s, "s4")
        self.assert_pending(s, 3)
        captures = [r["argv"] for r in self.records("child_started") if "serial_capture.py" in r["argv"][1]]
        self.assertEqual([argv[argv.index("--seconds") + 1] for argv in captures], ["180", "30"])
        self.assertEqual([r["returncode"] for r in self.records("analysis_done")], [0, 3])

    def test_stop_observations_and_missing_answer(self):
        for prompt in ("heat or smell", "buzzing", "moving", "invalid"):
            self.run_dir = self.tmp / prompt
            s = self.captures(U2)
            if prompt == "invalid":
                s.expect("heat or smell")
                s.send("")
                self.assert_pending(s, 1)
            else:
                self.observe(s, stop=prompt)
                self.assert_pending(s, 3)
                self.assertEqual(self.records("observation")[-1]["answer"], "yes")
            self.assertEqual(len(self.records("upload_started")), 1)

    def test_three_incomplete_or_declined_retry(self):
        for count in (1, 3):
            self.run_dir = self.tmp / f"attempts{count}"
            s = self.captures(BOOT, BOOT, BOOT)
            for _ in range(min(count, 2)):
                self.observe(s)
                s.expect("Retry")
                s.send("yes" if count == 3 else "no")
            self.assert_pending(s, count)
            self.assertEqual(len(self.records("capture_started")), count)
            self.assertEqual(len(self.records("upload_started")), 1)

    def test_existing_file_stops_capture(self):
        s = self.with_port()
        s.expect("s2: Retype")
        path = self.run_dir / "u2-capture-01.txt"
        path.write_text(U2)
        s.send(str(self.port))
        s.expect("Type UPLOAD")
        s.send("UPLOAD")
        self.assert_pending(s, 3)
        self.assertEqual(path.read_text(), U2)
        self.assertFalse(self.records("analysis_done"))

    def test_ctrl_c_at_bench_prompt(self):
        s = self.with_port()
        s.expect("s2: Retype")
        s.send(str(self.port))
        s.expect("Type UPLOAD")
        os.write(s.master, b"\x03")
        self.assert_pending(s, 130)
        self.assertEqual(self.events()[-1], ("interrupted", None))
        self.assertFalse(self.records("capture_started"))

    def test_term_keeps_partial_capture_without_analysis(self):
        s = self.captures(BOOT, WAIT="1")
        deadline = time.monotonic() + 5
        while not (self.home / "waiting").exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue((self.home / "waiting").exists())
        s.proc.terminate()
        self.assert_pending(s, 130)
        path = self.run_dir / "u2-capture-01.txt"
        self.assertIn(BOOT, path.read_text())
        self.assertEqual(self.records("capture_interrupted")[0]["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertFalse(self.records("analysis_done"))

    # Recovery uses real journals from earlier sessions, including crash prefixes.

    def resume(self, *extra):
        return Session(self, "--resume", str(self.run_dir), *extra)

    def reconfirm(self, *extra):
        s = self.resume(*extra)
        self.at_port(s)
        s.send(str(self.port))
        return s

    def cut_after(self, event, tail=b""):
        records = self.journal()
        last = self.records(event)[-1]
        path = self.run_dir / "journal.jsonl"
        path.write_bytes(b"".join(path.read_bytes().splitlines(True)[:records.index(last)+1]) + tail)

    def test_rehearsal_never_opens_port_or_becomes_real(self):
        s = self.start("--dry-run", env_extra={"BENCH_DRY_RUN": "0"})
        self.at_port(s)
        s.send(str(self.port))
        self.upload(s, rehearsal=True)
        self.upload(s, "s4", rehearsal=True)
        code, screen = s.finish()
        self.assertEqual(code, 0, screen)
        self.assertIn("rehearsal", screen.lower())
        self.assertNotIn("u2_packet", screen)
        self.assertTrue(self.journal()[0]["dry_run"])
        self.assertFalse(self.records("upload_done") or self.records("capture_started"))
        self.assertEqual(self.resume().finish()[0], 2)
        self.assertEqual(self.reconfirm("--dry-run").finish()[0], 0)
        self.assert_untouched(["version", "core list", "lib list"] * 2 + ["compile --fqbn"] * 4)

    def test_restore_only_pending_from_entry_and_no_u2(self):
        s = self.start("--restore-only")
        s.expect("Type 'photo'")
        s.send("")
        self.assert_pending(s, 1)
        self.assertEqual(self.resume().finish()[0], 2)
        (self.home / "1").write_text(RESTORE)
        s = self.reconfirm("--restore-only")
        self.upload(s, "s4")
        self.observe(s, False)
        code, screen = s.finish()
        self.assertEqual(code, 0, screen)
        self.assertNotIn("u2_packet", screen)
        self.assertFalse(self.journal()[-1]["restore_pending"])
        self.assertEqual([r["step"] for r in self.records("upload_started")], ["s4"])

    def test_resume_unknown_observation_then_explicit_retry(self):
        s = self.with_port()
        self.upload(s, answer="cancel")
        self.assert_pending(s, 1)
        (self.home / "1").write_text(U2)
        s = self.reconfirm()
        self.assertIn(PENDING, s.text)
        s.expect("observation capture")
        s.send("yes")
        self.observe(s)
        self.assert_pending(s, 1)
        self.assertEqual([r["step"] for r in self.records("step_done")], ["s0", "s1", "s0"])
        self.assertNotIn("upload -p", (self.home / "stub-calls").read_text())
        for reason in ("   ", "inspected again"):
            s = self.reconfirm("--allow-reupload", "s2")
            s.expect("reason")
            s.send(reason)
            if not reason.strip():
                self.assert_pending(s, 2)
                continue
            (self.home / "2").write_text(U2)
            self.upload(s)
            self.observe(s)
            s.expect("s4: Retype")
            s.send("")
            self.assert_pending(s, 2)
        self.assertEqual(self.records("upload_started")[-1]["reason"], "inspected again")
        self.assertEqual(self.records("capture_started")[-1]["attempt"], 2)
        self.assertEqual(self.reconfirm("--allow-reupload", "s2").finish()[0], 2)
        self.assertEqual(len(self.records("upload_started")), 2)

    def test_retry_limit_counts_interrupted_starts_and_torn_tail(self):
        s = self.with_port()
        self.upload(s, answer="cancel")
        self.assert_pending(s, 1)
        for n in (1, 2):
            self.cut_after("upload_started", b'{"seq":')
            s = self.reconfirm("--allow-reupload", "s2")
            self.assertIn("torn", s.text.lower())
            if n == 1:
                s.expect("reason")
                s.send("new attempt")
                self.upload(s, answer="cancel")
                self.assert_pending(s, 1)
            else:
                self.assert_pending(s, 2)
        self.assertEqual(len(self.records("upload_started")), 2)
        self.assertNotIn("upload -p", (self.home / "stub-calls").read_text())

    def test_resume_early_log_reanalyzes_and_skips_successful_uploads(self):
        s = self.captures(U2, RESTORE)
        self.observe(s)
        self.upload(s, "s4")
        s.expect("heat or smell")
        s.proc.terminate()
        self.assert_pending(s, 130)
        self.cut_after("capture_done")
        s = self.reconfirm()
        self.observe(s, False)
        code, screen = s.finish()
        self.assertEqual(code, 0, screen)
        self.assertIn("bench_log.py", screen)
        self.assertIn("restore_log.py", screen)
        self.assertIn("u2_packet.py", screen)
        self.assertEqual(len(self.records("upload_started")), 2)
        self.assertEqual(len(self.records("capture_started")), 2)
        self.assertEqual(len(self.records("confirmation")), 8)
        self.assertFalse(self.journal()[-1]["restore_pending"])

    def test_abandon_partial_and_missing_capture_consume_names(self):
        s = self.captures(BOOT, BOOT, BOOT)
        for n in (1, 2):
            s.expect("heat or smell")
            s.proc.terminate()
            self.assert_pending(s, 130)
            self.cut_after("capture_started")
            if n == 2:
                (self.run_dir / "u2-capture-02.txt").unlink()
            s = self.reconfirm()
        self.assert_pending(s, 3)
        self.assertTrue((self.run_dir / "u2-capture-01.txt").exists())
        self.assertEqual(len(self.records("capture_abandoned")), 2)
        self.assertEqual(len(self.records("capture_started")), 3)
        self.assertEqual(self.resume().finish()[0], 3)

    def test_resume_integrity_blocks_even_restore(self):
        s = self.captures(U2)
        self.observe(s)
        s.expect("s4: Retype")
        s.send("")
        self.assert_pending(s, 2)
        capture = self.run_dir / "u2-capture-01.txt"
        journal = self.run_dir / "journal.jsonl"
        for path in (journal, capture):
            original = path.read_bytes()
            path.write_bytes(b"{broken\n" + original)
            code, screen = self.resume("--restore-only").finish()
            self.assertEqual(code, 3, screen)
            self.assertIn(PENDING, screen)
            self.assertEqual(path.read_bytes(), b"{broken\n" + original)
            path.write_bytes(original)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "--allow-empty", "-qm", "changed"], env=self.env, check=True)
        code, screen = self.resume("--restore-only").finish()
        self.assertEqual(code, 3, screen)
        self.assertIn("HEAD", screen)
        self.assertIn(PENDING, screen)
        self.assertEqual(len(self.records("upload_started")), 1)

    def test_stale_lock_needs_confirmation_and_must_stay_stale(self):
        s = self.start()
        s.expect("Type 'photo'")
        lock = self.run_dir / "run.lock"
        self.assertEqual(self.resume().finish()[0], 2)
        self.assertEqual(lock.read_text(), f"{s.proc.pid}\n")
        s.kill()
        for action in ("decline", "replace"):
            r = self.resume()
            r.expect("nothing else")
            if action == "replace":
                lock.unlink()
                lock.write_text(f"{os.getpid()}\n")
            r.send("yes" if action == "replace" else "no")
            self.assertEqual(r.finish()[0], 2)
            self.assertTrue(lock.exists())
        self.assertEqual(self.resume().finish()[0], 2)
        self.assertEqual(lock.read_text(), f"{os.getpid()}\n")

    def test_stop_then_restore_only_rechecks_prior_stop_and_retries_s4(self):
        s = self.captures(BOOT * 2, RESTORE, RESTORE)
        self.assert_pending(s, 3)
        self.assertEqual(self.resume().finish()[0], 3)
        s = self.reconfirm("--restore-only")
        self.upload(s, "s4", "cancel")
        self.assert_pending(s, 1)
        s = self.reconfirm("--restore-only")
        s.expect("observation capture")
        s.send("yes")
        self.observe(s, False)
        self.assert_pending(s, 1)
        self.assertNotIn("s5", [r["step"] for r in self.records("step_done")])
        s = self.reconfirm("--restore-only", "--allow-reupload", "s4")
        s.expect("reason")
        s.send("restore after inspection")
        self.upload(s, "s4")
        self.observe(s, False)
        code, screen = s.finish()
        self.assertEqual(code, 0, screen)
        self.assertFalse(self.journal()[-1]["restore_pending"])
        self.assertNotIn("u2_packet", screen)
        self.assertEqual([r["step"] for r in self.records("upload_started")], ["s2", "s4", "s4"])
        self.assertEqual([r["attempt"] for r in self.records("capture_started")], [1, 1, 2])

    def test_killed_after_success_before_step_done_never_repeats_upload(self):
        s = self.captures(U2, U2)
        s.expect("heat or smell")
        s.kill()
        self.cut_after("upload_done")
        # No capture yet at this crash point.
        (self.run_dir / "u2-capture-01.txt").unlink()
        s = self.resume()
        s.expect("nothing else")
        s.send("yes")
        self.at_port(s)
        self.assertIn(PENDING, s.text)
        s.send(str(self.port))
        self.observe(s)
        s.expect("s4: Retype")
        s.send("")
        self.assert_pending(s, 2)
        self.assertEqual(len(self.records("upload_started")), 1)

    def test_restore_observation_stop_needs_new_capture(self):
        s = self.captures(U2, RESTORE, RESTORE)
        self.observe(s)
        self.upload(s, "s4")
        self.observe(s, False, "moving")
        self.assert_pending(s, 3)
        self.cut_after("observation")
        self.assertEqual(self.resume().finish()[0], 3)
        s = self.reconfirm("--restore-only")
        self.observe(s, False)
        code, screen = s.finish()
        self.assertEqual(code, 0, screen)
        self.assertEqual(len(self.records("upload_started")), 2)
        self.assertEqual(len(self.records("capture_started")), 3)

    def test_changed_analyzer_and_successful_replay_of_completed_steps(self):
        s = self.captures(U2, RESTORE)
        self.observe(s)
        self.upload(s, "s4")
        self.observe(s, False)
        self.assertEqual(s.finish()[0], 0)
        self.assertEqual(self.reconfirm().finish()[0], 0)
        # Isolate the analyzer-result check from the dirty-worktree guard.
        subprocess.run(["git", "-C", str(self.repo), "update-index", "--assume-unchanged", "tools/restore_log.py"],
                       env=self.env, check=True)
        (self.tools / "restore_log.py").write_text("raise SystemExit(1)\n")
        code, screen = self.reconfirm().finish()
        self.assertEqual(code, 3, screen)
        self.assertIn("Analyzer result changed", screen)
        self.assertEqual(len(self.records("upload_started")), 2)
        self.assertEqual(len(self.records("capture_started")), 2)

    def test_resume_rejects_unsafe_locks_journals_and_invalid_tail(self):
        s = self.start()
        s.expect("Type 'photo'")
        s.send("")
        s.finish()
        lock = self.run_dir / "run.lock"
        journal = self.run_dir / "journal.jsonl"
        for content in ("", "0", "-1", "not a PID", "9" * 30):
            lock.write_text(content)
            self.assertEqual(self.resume().finish()[0], 2)
            self.assertEqual(lock.read_text(), content)
        lock.unlink()
        lock.symlink_to(self.port)
        self.assertEqual(self.resume().finish()[0], 2)
        self.assertTrue(lock.is_symlink())
        lock.unlink()
        original = journal.read_bytes()
        for content in (original + b"{oops\n", original.replace(b'"seq": 1', b'"seq": 2'),
                        original.replace(b'"dry_run": false', b'"dry_run": true')):
            journal.write_bytes(content)
            self.assertEqual(self.resume().finish()[0], 3)
            self.assertEqual(journal.read_bytes(), content)
        journal.unlink()
        journal.symlink_to(self.port)
        self.assertEqual(self.resume().finish()[0], 3)
        self.assertEqual(self.port.read_text(), "not a device\n")
        self.assert_untouched()

    def test_unknown_resume_refusal_and_interruption_keep_warning(self):
        s = self.with_port()
        self.upload(s, answer="cancel")
        self.assert_pending(s, 1)
        for env in ("", "1"):
            s = Session(self, "--resume", str(self.run_dir), env_extra={"BENCH_DRY_RUN": env})
            code, screen = s.finish()
            self.assertEqual(code, 2, screen)
            self.assertIn(PENDING, screen)
        path = self.run_dir / "journal.jsonl"
        path.write_bytes(path.read_bytes().rstrip(b"\n"))
        s = self.resume()
        s.expect("Type 'photo'")
        self.assertIn("torn", s.text)
        s.send("")
        self.assert_pending(s, 1)
        s = self.reconfirm("--allow-reupload", "s2")
        s.expect("reason")
        s.send("try again")
        s.expect("s2: Retype")
        s.send(str(self.port))
        s.expect("Type UPLOAD")
        os.write(s.master, b"\x03")
        self.assert_pending(s, 130)
        self.assert_pending(self.reconfirm("--allow-reupload", "s2"), 2)
        self.assertEqual(len(self.records("upload_started")), 2)
        self.assertNotIn("upload -p", (self.home / "stub-calls").read_text())

    # lock and journal

    def test_lock_exists_while_running_and_is_released(self):
        s = self.start()
        self.at_port(s)
        lock = self.run_dir / "run.lock"
        self.assertEqual(lock.read_text(), f"{s.proc.pid}\n")
        s.send("")
        s.finish()
        self.assertFalse(lock.exists())
        self.assertTrue((self.run_dir / "journal.jsonl").is_file())

    def test_lock_is_exclusive_and_never_replaced(self):
        mod = load(TOOL, "runner_lock")
        d = self.tmp / "locked"
        d.mkdir()
        (d / "run.lock").write_text("12345\n")
        with self.assertRaises(FileExistsError):
            mod.acquire_lock(str(d))
        self.assertEqual((d / "run.lock").read_text(), "12345\n")
        d2 = self.tmp / "free"
        d2.mkdir()
        mod.acquire_lock(str(d2))
        with self.assertRaises(FileExistsError):
            mod.acquire_lock(str(d2))
        self.assertEqual((d2 / "run.lock").read_text(), f"{os.getpid()}\n")

    def test_journal_appends_and_fsyncs_every_record(self):
        mod = load(TOOL, "runner_journal")
        d = self.tmp / "j"
        d.mkdir()
        with mock.patch.object(mod.os, "fsync", wraps=os.fsync) as fsync:
            j = mod.Journal(str(d))
            base = fsync.call_count  # the directory entry sync
            for n in range(3):
                j.append("core", "probe", n=n)
                self.assertEqual(fsync.call_count, base + n + 1, "fsync must follow each record")
            j.close()
        text = (d / "journal.jsonl").read_text()
        self.assertTrue(text.endswith("\n"))
        self.assertEqual([json.loads(line)["n"] for line in text.splitlines()], [0, 1, 2])
        with self.assertRaises(FileExistsError):  # an existing journal is never reopened
            mod.Journal(str(d))
        self.assertEqual((d / "journal.jsonl").read_text(), text)

    def test_journal_carries_no_verdict_labels(self):
        s = self.start()
        self.at_port(s)
        s.send(str(self.port))
        s.expect("s2: Retype")
        s.send("")
        s.finish()
        text = (self.run_dir / "journal.jsonl").read_text().lower()
        for word in ("pass", "synthetic", "success"):
            self.assertNotIn(word, text)

    # interruption

    def test_sigint_and_sigterm_are_journaled_and_release_the_lock(self):
        for sig in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(sig=sig.name):
                shutil.rmtree(self.run_dir, ignore_errors=True)
                s = self.start()
                self.at_port(s)
                s.proc.send_signal(sig)
                code, text = s.finish()
                self.assertEqual(code, 130, text)
                self.assertEqual(self.events()[-1], ("interrupted", None))
                self.assertFalse((self.run_dir / "run.lock").exists())
                self.assertNotIn("port_accepted", (self.run_dir / "journal.jsonl").read_text())

    def test_signals_stop_the_child_group_even_if_grandchild_ignores_them(self):
        for command in ("doctor", "u1", "upload", "monitor"):
            for sig in (signal.SIGINT, signal.SIGTERM):
                with self.subTest(command=command, sig=sig.name):
                    self.run_dir = self.tmp / f"{command}-{sig.name}"
                    ready = self.home / "grandchild"
                    ready.unlink(missing_ok=True)
                    session = self.with_port(env_extra={"HANG": command})
                    later = command in ("upload", "monitor")
                    if later:
                        self.upload(session)
                    deadline = time.monotonic() + 5
                    while not ready.exists() and time.monotonic() < deadline and session.proc.poll() is None:
                        time.sleep(0.02)
                    self.assertTrue(ready.exists(), session.read(timeout=0.1))
                    pids = ready.read_text().split()
                    expected = [self.checklist_call(), self.bench_call("doctor")]
                    if command == "u1":
                        expected.append(self.bench_call("u1"))
                    if later:
                        event = "upload_started" if command == "upload" else "capture_started"
                        self.assertTrue(self.records(event)[-1]["restore_pending"])
                        expected = [(r["step"], r["argv"]) for r in self.records("child_started")]
                    self.check_calls(*expected)  # Starts are recorded while the child is still running.
                    self.assertTrue((self.run_dir / "run.lock").exists())
                    started = time.monotonic()
                    session.proc.send_signal(sig)
                    time.sleep(0.1)
                    session.proc.send_signal(sig)
                    code, screen = session.finish()
                    self.assertEqual(code, 130, screen)
                    self.assertEqual(PENDING in screen, later)
                    self.assertLess(time.monotonic() - started, 5)
                    for pid in pids:
                        status = subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True,
                                                text=True, timeout=5).stdout.strip()
                        self.assertTrue(not status or status.startswith("Z"), f"PID {pid} still running: {status}")
                    self.check_calls(*expected)
                    self.assertEqual(len(self.child_results()), len(expected))
                    self.assertEqual(self.events()[-1], ("interrupted", None))
                    self.assertFalse((self.run_dir / "run.lock").exists())
                    self.assertEqual(list(Path(self.env["TMPDIR"]).iterdir()), [])

    # scope

    def test_source_does_not_automate_terminal_input_or_upload(self):
        source = TOOL.read_text()
        code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
        for needle in (r"os\.system", r"os\.exec", r"os\.spawn", r"os\.fork", r"\bpty\b", r"UPLOAD",
                       r"\.communicate\(", r"stdin\s*=", r"input\s*=", r"\.stdin\.write"):
            with self.subTest(needle=needle):
                self.assertIsNone(re.search(needle, code.split('"""', 2)[2]), needle)


if __name__ == "__main__":
    unittest.main()
