"""Interactive Stage A runner (docs/STAGE_A_RUNNER.md, Issue #178).

  python3 tools/stage_a_run.py --run-dir NEW

Runs the checklist, build checks, temporary and production uploads,
bounded captures, analysis and operator observations in one terminal.
Exit 0: complete (serial evidence only). Exit 1: unfinished or unknown upload.
Exit 2: refused or invalid. Exit 3: stopped. Exit 130: interrupted.
Tests: python3 tools/test_stage_a_run.py (synthetic, pseudo-terminal).
"""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import time

TOOLS = Path(__file__).resolve().parent
BENCH = str(TOOLS / "bench.sh")
U2_SECONDS, RESTORE_SECONDS, MAX_SECONDS = 180, 30, 600
MAX_ATTEMPTS = 3
SHUTDOWN = "switch off any servo power, unplug USB, disconnect external power and report."
JOURNAL, LOCK = "journal.jsonl", "run.lock"


def load_confirmations():
    """CONFIRMATIONS of stage_a_checklist.py, loaded by file path so the wording stays single-source."""
    spec = importlib.util.spec_from_file_location("stage_a_checklist", TOOLS / "stage_a_checklist.py")
    previous = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return dict(module.CONFIRMATIONS)
    finally:
        sys.dont_write_bytecode = previous


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def acquire_lock(run_dir):
    """Exclusive create of run.lock holding our PID. Raises FileExistsError if it exists; never removes one."""
    fd = os.open(os.path.join(run_dir, LOCK), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, f"{os.getpid()}\n".encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    fsync_dir(run_dir)


class Journal:
    """Append-only JSON lines; each record is one write, flushed and fsynced before append() returns."""

    def __init__(self, run_dir):
        self.fd = os.open(os.path.join(run_dir, JOURNAL), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
        fsync_dir(run_dir)
        self.seq = 0

    def append(self, step, event, **fields):
        self.seq += 1
        record = {"seq": self.seq, "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "step": step, "event": event, **fields}
        data = (json.dumps(record, sort_keys=True) + "\n").encode()
        if os.write(self.fd, data) != len(data):
            raise OSError("short journal write")
        os.fsync(self.fd)

    def close(self):
        os.close(self.fd)


def port_problem(port):
    """Reason the typed port is not acceptable, or None. Never opens the port."""
    if not port:
        return "empty"
    if port != port.strip():
        return "leading or trailing whitespace"
    if not port.isprintable():
        return "control characters"
    if port.upper() == "PORT":
        return "placeholder PORT"
    if port.startswith("-"):
        return "starts with '-' (looks like an option)"
    if not os.path.exists(port):
        return "does not exist"
    return None


class Interruption:
    def __init__(self):
        self.signum = None
        self.reading = False

    def handle(self, signum, frame):
        # Defer interruptions around spawn, journaling and cleanup. Only input needs to be unblocked.
        if self.signum is None:
            self.signum = signum
            if self.reading:
                raise KeyboardInterrupt

    def check(self):
        if self.signum is not None:
            raise KeyboardInterrupt

    def ask(self, prompt):
        try:
            self.reading = True
            self.check()
            return input(prompt)
        except EOFError:
            return None
        finally:
            self.reading = False


def signal_group(pgid, sig):
    try:
        os.killpg(pgid, sig)
    except ProcessLookupError:
        return False
    return True


def stop_child(child, received):
    escalation = [signal.SIGTERM, signal.SIGKILL]
    if received == signal.SIGINT:
        escalation.insert(0, signal.SIGINT)
    for sig in escalation:
        if not signal_group(child.pid, sig):
            break
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            # The shell can exit while its CLI or a compiler still holds the process group.
            if child.poll() is not None and not signal_group(child.pid, 0):
                return
            time.sleep(0.05)
    try:
        child.wait(timeout=0.5)
    except subprocess.TimeoutExpired:
        print(f"stage_a_run: child PID {child.pid} has not exited after SIGKILL", file=sys.stderr)


class Halt(Exception):
    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status


class Stages:
    """One forward-only run. Only an incomplete analysis can lead to another capture."""

    def __init__(self, journal, interruption, args):
        self.journal = journal
        self.interruption = interruption
        self.args = args
        self.restore_pending = False
        self.unknown_upload = False
        self.completed = []
        self.captures = {}

    def check_port(self, step):
        self.interruption.check()
        if not os.path.exists(self.port):
            self.journal.append(step, "port_lost", port=self.port)
            raise Halt(3, f"Port {self.port} disappeared.")

    def done(self, step):
        self.check_port(step)
        # The only route to s5 completion is through a recorded s4 upload.
        pending = self.restore_pending and step != "s5"
        self.journal.append(step, "step_done", restore_pending=pending)
        self.restore_pending = pending
        self.completed.append(step)

    def child(self, step, argv, *, capture=False):
        self.check_port(step)
        journal, interruption = self.journal, self.interruption
        print(f"{step}: {shlex.join(argv)}", flush=True)
        journal.append(step, "child_started", argv=argv)
        interruption.check()
        try:
            # Inherit the terminal directly. The runner stays in the foreground to
            # receive Ctrl-C and can signal the entire isolated child group.
            child = subprocess.Popen(argv, start_new_session=True)
        except OSError as error:
            journal.append(step, "child_launch_failed", error=str(error))
            interruption.check()
            raise Halt(2, f"Cannot start {argv[0]}: {error.strerror}") from error
        while interruption.signum is None and child.poll() is None:
            time.sleep(0.05)
        if interruption.signum is not None:
            # Let serial_capture flush buffered lines in finally. Default TERM bypasses it.
            stop_child(child, signal.SIGINT if capture else interruption.signum)
        journal.append(step, "child_done", returncode=child.returncode)
        interruption.check()
        if signal_group(child.pid, 0):
            stop_child(child, signal.SIGTERM)
            raise Halt(3, "Child left processes running. Check the port before reuse.")
        return child.returncode

    def upload(self, step, command, build):
        self.check_port(step)
        argv = [BENCH, command, self.port]
        fqbn = os.environ.get("FQBN") or "esp32:esp32:esp32"
        print(f"{build} (FQBN={fqbn})\n{shlex.join(argv)}")
        typed = self.interruption.ask(f"{step}: Retype the full port name to proceed: ")
        self.check_port(step)
        if typed != self.port:
            self.journal.append(step, "port_refused", reason="port mismatch")
            raise Halt(2, "Port does not match the original name.")

        self.journal.append(step, "upload_started", argv=argv, fqbn=fqbn, restore_pending=True)
        self.restore_pending = True
        self.unknown_upload = True
        status = self.child(step, argv)
        self.journal.append(step, "upload_done", returncode=status, restore_pending=True,
                            outcome="unknown" if status else "completed")
        if status:
            raise Halt(1, "Upload outcome unknown.")
        self.unknown_upload = False
        self.done(step)

    def observe(self, step, path):
        questions = [("heat_or_smell", "Any heat or smell"), ("buzzing", "Any buzzing"),
                     ("motion", "Anything moving"), ("led", "Did the LED blink 1-3 times")]
        for item, question in questions:
            answer = self.interruption.ask(f"{question}? (yes/no): ")
            self.journal.append(step, "observation", path=path, item=item, answer=answer)
            if item != "led" and answer == "yes":
                raise Halt(3, question + "? yes")
            self.check_port(step)
            if answer not in ("yes", "no"):
                raise Halt(1, "Observation requires yes or no.")
        if step == "s3":
            answer = self.interruption.ask("Measured timer interval (Enter if not timed): ")
            self.journal.append(step, "observation", path=path, item="interval", answer=answer)
            self.check_port(step)
            if answer is None:
                raise Halt(1, "Observation interrupted by end of input.")

    def hash_capture(self, path):
        if not os.path.isfile(path) or os.path.islink(path):
            return None
        sha = hashlib.sha256()
        with open(path, "rb") as data:
            for chunk in iter(lambda: data.read(65536), b""):
                sha.update(chunk)
        self.captures[path] = sha.hexdigest()
        return self.captures[path]

    def capture_once(self, step, path, attempt, seconds):
        self.check_port(step)
        if os.path.lexists(path):
            raise Halt(3, f"Capture path already exists: {path}")
        if step == "s3":
            print("If needed, press EN/reset once after capture starts.")
        argv = [sys.executable, str(TOOLS / "serial_capture.py"), "--port", self.port,
                "--out", path, "--seconds", str(seconds)]
        self.journal.append(step, "capture_started", path=path, attempt=attempt, seconds=seconds,
                            restore_pending=self.restore_pending)
        try:
            status = self.child(step, argv, capture=True)
        except KeyboardInterrupt:
            self.journal.append(step, "capture_interrupted", path=path, sha256=self.hash_capture(path))
            raise
        digest = self.hash_capture(path) if status in (0, 1) else None
        self.journal.append(step, "capture_done", path=path, returncode=status, sha256=digest)
        if digest is None or not os.path.getsize(path):
            raise Halt(3, "Capture failed or produced no output.")

    def capture(self, step, name, seconds, analyzer):
        for attempt in range(1, MAX_ATTEMPTS + 1):
            path = str(Path(self.args.run_dir).absolute() / f"{name}-capture-{attempt:02}.txt")
            self.capture_once(step, path, attempt, seconds)
            # Early EOF can still leave a complete sequence or evidence of a STOP.
            result = self.child(step, [sys.executable, "-B", *analyzer, path])
            self.journal.append(step, "analysis_done", path=path, returncode=result)
            if result == 2:
                raise Halt(2, "Analyzer usage or input error.")
            if result not in (0, 1):
                raise Halt(3, "Analyzer stopped.")
            if result == 1 and attempt == MAX_ATTEMPTS:
                raise Halt(3, "Three incomplete captures.")
            self.check_port(step)
            self.observe(step, path)
            if result == 0:
                self.done(step)
                return path
            retry = self.interruption.ask(f"Retry {name} capture? (yes/no): ")
            self.journal.append(step, "retry", path=path, answer=retry)
            self.check_port(step)
            if retry != "yes":
                raise Halt(1, "Incomplete analysis.")

    def execute(self, confirmations, port):
        self.port = port
        checklist = [sys.executable, str(TOOLS / "stage_a_checklist.py")]
        for name in confirmations:
            checklist.extend(["--confirm", name])
        status = self.child("s0", checklist + ["--port", port])
        if status:
            raise Halt(2 if status == 2 else 3, "Checklist did not complete successfully.")
        self.done("s0")
        for command in ("doctor", "u1"):
            if self.child("s1", [BENCH, command]):
                raise Halt(3, f"Failed {command} check.")
        self.done("s1")
        self.upload("s2", "u2", "Temporary 60 s build")
        u2 = self.capture("s3", "u2", self.args.u2_seconds, [str(TOOLS / "bench_log.py"), "u2"])
        self.upload("s4", "flash-main", "Tracked production build (6 h timer)")
        restore = self.capture("s5", "restore", self.args.restore_seconds, [str(TOOLS / "restore_log.py")])
        print("Serial evidence only. Prepare metadata separately and wait for review before Stage B.")
        print(shlex.join(["python3", "tools/u2_packet.py", "meta.json", u2, restore]))

    def summary(self):
        if self.restore_pending:
            print("BOARD MAY STILL CARRY THE 60 s BUILD")
        if self.completed:
            print("Steps done:", ", ".join(self.completed))
        for path, digest in self.captures.items():
            print(f"{digest}  {path}")


def run(args, confirmations, interruption):
    journal = Journal(args.run_dir)
    stages = Stages(journal, interruption, args)
    try:
        journal.append("core", "run_start")
        interruption.check()
        print("Stage A includes real uploads. Close other serial monitors before starting.\n")
        for name, text in confirmations.items():
            print(f"{name}: {text}")
            answer = interruption.ask(f"Type '{name}' to confirm (anything else leaves it unconfirmed): ")
            interruption.check()
            ok = answer == name
            journal.append("core", "confirmation", item=name, confirmed=ok)
            if not ok:
                print(f"\nNOT CONFIRMED: {name}. Stopping; nothing was run. Start a new run directory to try again.")
                journal.append("core", "run_end", outcome="unconfirmed", item=name)
                return 1
        print("\nType the full port name. There is no default and none is selected for you (see: tools/bench.sh ports).")
        port = interruption.ask("Port: ")
        interruption.check()
        problem = "no input" if port is None else port_problem(port)
        if problem:
            journal.append("core", "port_refused", reason=problem)
            journal.append("core", "run_end", outcome="refused")
            print(f"\nPORT REFUSED: {problem}. Nothing was run.")
            return 2
        journal.append("core", "port_accepted", port=port)
        print(f"\nPort {port} exists (not opened, not verified as a board).")
        try:
            stages.execute(confirmations, port)
            status, outcome = 0, "complete"
        except Halt as error:
            status = error.status
            outcome = {1: "unfinished", 2: "refused", 3: "stopped"}[status]
            if status == 1 and stages.unknown_upload:
                outcome = "unknown_upload"
            print(f"{outcome.upper().replace('_', ' ')}: {error}")
            if status == 3 or stages.unknown_upload:
                print(SHUTDOWN)
        interruption.check()
        journal.append("core", "run_end", outcome=outcome, restore_pending=stages.restore_pending)
        return status
    except KeyboardInterrupt:
        journal.append("core", "interrupted", restore_pending=stages.restore_pending)
        print("\nInterrupted.")
        if stages.unknown_upload:
            print("Upload outcome unknown.", SHUTDOWN)
        return 130
    except OSError as error:
        print(f"STOPPED: {error}", SHUTDOWN, file=sys.stderr)
        return 3
    finally:
        stages.summary()
        journal.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Interactive Stage A runner with real uploads.")
    ap.add_argument("--run-dir", required=True, help="NEW directory for this run; an existing one is refused")
    ap.add_argument("--u2-seconds", type=int, default=U2_SECONDS, help=f"U2 capture length (1-{U2_SECONDS})")
    ap.add_argument("--restore-seconds", type=int, default=RESTORE_SECONDS,
                    help=f"restore capture length (1-{RESTORE_SECONDS})")
    args = ap.parse_args(argv)
    if not (1 <= args.u2_seconds <= min(U2_SECONDS, MAX_SECONDS)
            and 1 <= args.restore_seconds <= min(RESTORE_SECONDS, MAX_SECONDS)):
        ap.error("capture durations must be positive and cannot exceed their defaults")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("stage_a_run: stdin and stdout must be a terminal; nothing was created or run.", file=sys.stderr)
        return 2
    if "BENCH_DRY_RUN" in os.environ:
        print("stage_a_run: BENCH_DRY_RUN is set. Dry-run sessions are unavailable.", file=sys.stderr)
        return 2
    try:
        confirmations = load_confirmations()
    except OSError as error:
        print(f"stage_a_run: cannot load checklist confirmations: {error}", file=sys.stderr)
        return 2
    interruption = Interruption()
    handlers = {sig: signal.signal(sig, interruption.handle) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        try:
            os.mkdir(args.run_dir, 0o700)  # Parent must exist; an existing path (even empty) is refused.
        except OSError as e:
            print(f"stage_a_run: cannot create new run directory {args.run_dir}: {e.strerror}", file=sys.stderr)
            return 2
        try:
            acquire_lock(args.run_dir)
        except OSError as e:
            print(f"stage_a_run: cannot take {LOCK} in {args.run_dir}: {e.strerror}", file=sys.stderr)
            return 2
        try:
            return run(args, confirmations, interruption)
        finally:
            os.unlink(os.path.join(args.run_dir, LOCK))
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    sys.exit(main())
