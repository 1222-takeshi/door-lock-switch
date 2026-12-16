"""Unfinished Stage A runner through s0 and s1 (docs/STAGE_A_RUNNER.md, Issue #176).

  python3 tools/stage_a_run.py --run-dir NEW

Requires a terminal, a new run directory, four typed confirmations and a typed existing port.
Runs the read-only checklist, then bench.sh doctor and u1. The port is checked by name only.
Each child command and result is journaled. Upload, capture and later stages are future work.

Exit 1: unfinished or unconfirmed. Exit 2: refused or invalid.
Exit 3: checklist findings, failed build check or lost port. Exit 130: interrupted.
Tests: python3 tools/test_stage_a_run.py (synthetic, pseudo-terminal).
"""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import time

JOURNAL, LOCK = "journal.jsonl", "run.lock"


def load_confirmations():
    """CONFIRMATIONS of stage_a_checklist.py, loaded by file path so the wording stays single-source."""
    spec = importlib.util.spec_from_file_location("stage_a_checklist", Path(__file__).resolve().with_name("stage_a_checklist.py"))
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


def run_child(journal, step, argv, interruption):
    interruption.check()
    print(f"{step}: {shlex.join(argv)}", flush=True)
    journal.append(step, "child_started", argv=argv)
    interruption.check()
    try:
        child = subprocess.Popen(argv, start_new_session=True)
    except OSError as error:
        journal.append(step, "child_launch_failed", error=str(error))
        print(f"stage_a_run: cannot start {argv[0]}: {error.strerror}", file=sys.stderr)
        interruption.check()
        return None
    while interruption.signum is None and child.poll() is None:
        time.sleep(0.05)
    if interruption.signum is not None:
        stop_child(child, interruption.signum)
    journal.append(step, "child_done", returncode=child.returncode)
    interruption.check()
    return child.returncode


def run_checks(journal, confirmations, port, interruption):
    tools = Path(__file__).resolve().parent
    checklist = [sys.executable, str(tools / "stage_a_checklist.py")]
    for name in confirmations:
        checklist.extend(["--confirm", name])
    checklist.extend(["--port", port])
    bench = str(tools / "bench.sh")
    for step, commands in (("s0", [checklist]), ("s1", [[bench, "doctor"], [bench, "u1"]])):
        for argv in commands:
            status = run_child(journal, step, argv, interruption)
            if status is None or (step == "s0" and status == 2):
                return 2
            if status != 0:
                return 3
            if not os.path.exists(port):
                journal.append(step, "port_lost", port=port)
                print(f"Port {port} disappeared.")
                return 3
        journal.append(step, "step_done")
    return 1


def run(run_dir, confirmations, interruption):
    journal = Journal(run_dir)
    try:
        journal.append("core", "run_start")
        interruption.check()
        print("Stage A runner: this version ends after the checklist and build checks.\n")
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
        status = run_checks(journal, confirmations, port, interruption)
        interruption.check()
        journal.append("core", "run_end", outcome={1: "unfinished", 2: "refused", 3: "stopped"}[status])
        if status == 1:
            print("UNFINISHED: s0 and s1 complete. Nothing was uploaded or captured.")
        elif status == 2:
            print("REFUSED: checklist usage error or command could not start.")
        else:
            print("STOPPED: switch off any servo power, unplug USB, disconnect external power and report.")
        return status
    except KeyboardInterrupt:
        journal.append("core", "interrupted")
        print("\nInterrupted. Nothing was uploaded or captured.")
        return 130
    finally:
        journal.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Unfinished Stage A runner through the checklist and build checks.")
    ap.add_argument("--run-dir", required=True, help="NEW directory for this run; an existing one is refused")
    args = ap.parse_args(argv)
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
            return run(args.run_dir, confirmations, interruption)
        finally:
            os.unlink(os.path.join(args.run_dir, LOCK))
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    sys.exit(main())
