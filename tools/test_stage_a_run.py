"""Synthetic tests for the unfinished Stage A runner through a pseudo-terminal.

They use a temporary checkout and toolchain, a stub arduino-cli, and a plain file or FIFO as the port.
"""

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
import time
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
TOOL = HERE / "stage_a_run.py"
ITEMS = ("photo", "board", "gpio35-gnd", "no-servo")
sys.dont_write_bytecode = True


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
                                     stdout=slave, stderr=slave, env=env, cwd=test.tmp, close_fds=True)
        os.close(slave)
        self.master, self.text = master, ""
        self.addcleanup = test.addCleanup(self.kill)

    def read(self, until=None, timeout=15):
        end = time.time() + timeout
        while time.time() < end and (until is None or until not in self.text):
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
        assert prompt in self.text, f"no {prompt!r} in {self.text!r}"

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
        for name in ("stage_a_run.py", "stage_a_checklist.py", "preflight.py", "bench.sh"):
            shutil.copy(HERE / name, self.tools)
        for name in ("firmware/door_lock.ino", "firmware/battery_estimator.h",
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
        or args[0] == "compile" and os.environ.get("HANG") == "u1"):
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
        for args in ((), ("--run-dir", str(self.run_dir), "--port", str(self.port)), ("--run-dir", str(self.run_dir), "--resume", "x")):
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

    def test_accepted_port_still_ends_unfinished_with_exit_1(self):
        fifo = self.tmp / "ttyFIFO"
        os.mkfifo(fifo)  # Opening it with no peer would block or fail, so a hang or error shows an open.
        for port in (self.port, fifo):
            with self.subTest(port=port.name):
                shutil.rmtree(self.run_dir, ignore_errors=True)
                calls = self.home / "stub-calls"
                calls.unlink(missing_ok=True)
                s = self.with_port(port)
                code, text = s.finish()
                self.assertEqual(code, 1, text)
                self.assertIn("UNFINISHED", text)
                self.assertIn("Nothing was uploaded or captured", text)
                self.assertLess(text.index("RESULT: READY"), text.index("doctor: OK"))
                self.assertLess(text.index("doctor: OK"), text.index("U1: both sketches compile"))
                self.check_calls(self.checklist_call(port), self.bench_call("doctor"), self.bench_call("u1"))
                self.assertEqual(self.child_results(), [("s0", 0), ("s1", 0), ("s1", 0)])
                self.assertEqual([r["step"] for r in self.journal() if r["event"] == "step_done"], ["s0", "s1"])
                self.assertEqual(self.events()[-1], ("run_end", "unfinished"))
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
        s.finish()
        text = (self.run_dir / "journal.jsonl").read_text().lower()
        for word in ("pass", "synthetic", "sha256", "success"):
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

    def test_signals_stop_the_build_group_even_if_grandchild_ignores_them(self):
        for command in ("doctor", "u1"):
            for sig in (signal.SIGINT, signal.SIGTERM):
                with self.subTest(command=command, sig=sig.name):
                    self.run_dir = self.tmp / f"{command}-{sig.name}"
                    ready = self.home / "grandchild"
                    ready.unlink(missing_ok=True)
                    session = self.with_port(env_extra={"HANG": command})
                    deadline = time.monotonic() + 5
                    while not ready.exists() and time.monotonic() < deadline and session.proc.poll() is None:
                        time.sleep(0.02)
                    self.assertTrue(ready.exists(), session.read(timeout=0.1))
                    pids = ready.read_text().split()
                    expected = [self.checklist_call(), self.bench_call("doctor")]
                    if command == "u1":
                        expected.append(self.bench_call("u1"))
                    self.check_calls(*expected)  # The starts are recorded while the child is still running.
                    self.assertTrue((self.run_dir / "run.lock").exists())
                    started = time.monotonic()
                    session.proc.send_signal(sig)
                    time.sleep(0.1)
                    session.proc.send_signal(sig)
                    code, screen = session.finish()
                    self.assertEqual(code, 130, screen)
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
        for needle in (r"os\.system", r"os\.exec", r"os\.spawn", r"os\.fork", r"\bpty\b", r"UPLOAD", r"\.communicate\("):
            with self.subTest(needle=needle):
                self.assertIsNone(re.search(needle, code.split('"""', 2)[2]), needle)

    def test_no_stage_a_step_exit_zero(self):
        # Exit 0 means a complete run; the core can never claim it.
        self.assertIsNone(re.search(r"return 0\b|sys\.exit\(0\)", TOOL.read_text()))


if __name__ == "__main__":
    unittest.main()
