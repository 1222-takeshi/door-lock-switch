"""Exercise the unfinished Stage B runner on a pty with saved logs and a stub CLI."""

import hashlib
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
        for name in ("firmware/door_lock.ino", "firmware/battery_estimator.h",
                     "tools/light_servo_bench/light_servo_bench.ino"):
            self.write(self.repo / name, "// synthetic fixture\n")
        # Put the fixture first for subprocesses even on hosts with a system CLI.
        home = self.tmp / "home"
        data, user = home / "data", home / "user"
        self.write(data / "packages/esp32/hardware/esp32/4.0.0/platform.txt", "")
        self.write(user / "libraries/ESP32Servo/library.properties", "name=ESP32Servo\nversion=3.2.1\n")
        self.calls = home / "calls"
        cli = home / ".local/bin/arduino-cli"
        self.write(cli, """#!/bin/sh
printf '%s\n' "$*" >> "$HOME/calls"
case "$*" in
    version) echo 'synthetic version' ;;
    'core list')
        if [ "${HANG_DOCTOR:-}" = 1 ]; then
            echo "$$" > "$HOME/doctor-pid"
            exec sleep 20
        fi
        [ "${FAIL_DOCTOR:-}" != 1 ] && echo 'esp32:esp32 4.0.0' ;;
    'lib list') echo 'ESP32Servo 3.2.1' ;;
    *) exit 99 ;;
esac
""")
        cli.chmod(0o755)
        self.env = dict(PATH=f"{cli.parent}:/usr/bin:/bin", HOME=str(home),
                        ARDUINO_DIRECTORIES_DATA=str(data), ARDUINO_DIRECTORIES_USER=str(user))
        self.git("init", "-q")
        self.commit = self.commit_fixture()
        self.u2, self.restore = self.tmp / "u2 log.txt", self.tmp / "restore.txt"
        self.u2.write_text(U2, encoding="utf-8")
        self.restore.write_text(RESTORE, encoding="utf-8")
        self.port = self.tmp / "tty FAKE0"
        self.port.touch()
        self.run_dir = self.tmp / "run"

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

    def finish(self, session, status, *, shutdown=False, answer="", locked=False):
        if shutdown:
            session.read("Type 'servo-power-off'")
            session.send(answer)
        session.read()
        self.assertEqual(session.proc.wait(timeout=2), status, session.screen)
        self.assertEqual((self.run_dir / "run.lock").exists(), locked)
        if shutdown:
            self.assertIn(SHUTDOWN, session.screen)
        return session.screen

    def journal(self):
        return [json.loads(line) for line in (self.run_dir / "journal.jsonl").read_text().splitlines()]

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
                     "segment length", "port flag", "confirm flag", "resume", "dry-run", "environment"):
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
                elif kind in ("resume", "dry-run"):
                    extra = ("--resume", str(self.run_dir)) if kind == "resume" else ("--dry-run",)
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
        session.read("Stage B runner UNFINISHED")
        checklist = self.run_dir / "stage-b-checklist-01.txt"
        checklist.write_text("existing output")
        self.answer_gates(session, stop="usb-only", answer="usb-only")
        screen = self.finish(session, 3, shutdown=True)
        self.assertNotIn("Type 'u3-go'", screen)
        self.assertEqual(checklist.read_text(), "existing output")
        self.assertEqual(len([r for r in self.journal() if r["event"] == "child_started"]), 4)

    def test_port_is_typed_and_only_b0_to_b3_run(self):
        session = self.start(PORT="/ignored")
        self.answer_gates(session)
        self.assertEqual((self.run_dir / "run.lock").read_text(), f"{session.proc.pid}\n")
        self.assertIn("REFUSED", self.finish(self.start(), 2, locked=True))
        session.send(str(self.port))
        screen = self.finish(session, 1, shutdown=True, answer="servo-power-off")
        self.assertIn("UNFINISHED", screen)
        self.assertIn("Steps done: b0, b1, b2, b3", screen)
        self.assertEqual(self.calls.read_text().splitlines(), ["version", "core list", "lib list"])
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertFalse(list(self.tools.glob("__pycache__")))
        self.assertEqual(self.u2.read_bytes(), U2.encode())
        self.assertEqual(self.restore.read_bytes(), RESTORE.encode())
        journal = self.journal()
        self.assertEqual(journal[0]["commit"], self.commit)
        self.assertEqual(journal[-1]["outcome"], "unfinished")
        self.assertEqual(journal[-2]["event"], "shutdown_confirmation")
        checksum = ""
        for seq, entry in enumerate(journal, 1):
            record = entry.copy()
            recorded = record.pop("checksum")
            self.assertEqual(record["seq"], seq)
            checksum = hashlib.sha256(checksum.encode() + json.dumps(record, sort_keys=True).encode()).hexdigest()
            self.assertEqual(recorded, checksum)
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


if __name__ == "__main__":
    unittest.main()
