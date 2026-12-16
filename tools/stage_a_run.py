"""Stage A runner CORE (docs/STAGE_A_RUNNER.md, Issue #174). UNFINISHED: no step of Stage A runs.

  python3 tools/stage_a_run.py --run-dir NEW

Implemented: refuse without a TTY on stdin and stdout (exit 2, nothing created); create the NEW run
directory (never reused); take run.lock with exclusive create; append journal.jsonl with a flush and
fsync per record; ask the four typed confirmations (photo, board, gpio35-gnd, no-servo; the wording is
the CONFIRMATIONS text of stage_a_checklist.py); ask for the port by typed full name and check that it
is explicit and exists. The port is never opened, selected, defaulted or read from the environment.

NOT implemented: preflight, doctor/u1, upload, capture, analysis, observations, resume, --restore-only,
--dry-run, retry limits, child processes and signal cleanup of children. No child process is started, so
nothing is uploaded or captured and no hardware is touched. The journal is runner bookkeeping, not
evidence: it carries no pass, fail or synthetic label.

Exit 1: finished the core steps and stopped; the run is UNFINISHED (0 is reserved for a complete run, which
this core cannot produce) or a confirmation was not typed. Exit 2: refused or invalid (no TTY, existing
or unusable run dir, bad or missing port). Exit 130: interrupted.
Tests: python3 tools/test_stage_a_run.py (synthetic, pseudo-terminal).
"""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import signal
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


def ask(prompt):
    """One typed line from the terminal; None at end of input."""
    try:
        return input(prompt)
    except EOFError:
        return None


def interrupt(signum, frame):
    raise KeyboardInterrupt


def run(run_dir, confirmations):
    journal = Journal(run_dir)
    try:
        journal.append("core", "run_start", core_only=True)
        print("Stage A runner CORE: UNFINISHED. It asks for confirmations and a port, then stops.")
        print("It runs no preflight, build, upload or capture and opens no port.\n")
        for name, text in confirmations.items():
            print(f"{name}: {text}")
            answer = ask(f"Type '{name}' to confirm (anything else leaves it unconfirmed): ")
            ok = answer == name
            journal.append("core", "confirmation", item=name, confirmed=ok)
            if not ok:
                print(f"\nNOT CONFIRMED: {name}. Stopping; nothing was run. Start a new run directory to try again.")
                journal.append("core", "run_end", outcome="unconfirmed", item=name)
                return 1
        print("\nType the full port name. There is no default and none is selected for you (see: tools/bench.sh ports).")
        port = ask("Port: ")
        problem = "no input" if port is None else port_problem(port)
        if problem:
            journal.append("core", "port_refused", reason=problem)
            journal.append("core", "run_end", outcome="refused")
            print(f"\nPORT REFUSED: {problem}. Nothing was run.")
            return 2
        journal.append("core", "port_accepted", port=port)
        journal.append("core", "run_end", outcome="unfinished")
        print(f"\nPort {port} exists (not opened, not verified as a board).")
        print("UNFINISHED: preflight, upload, capture and analysis are not implemented in this core. Nothing was uploaded or captured.")
        return 1
    except KeyboardInterrupt:
        journal.append("core", "interrupted")
        print("\nInterrupted. Nothing was uploaded or captured.")
        return 130
    finally:
        journal.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Stage A runner core (unfinished): confirmations and port only.")
    ap.add_argument("--run-dir", required=True, help="NEW directory for this run; an existing one is refused")
    args = ap.parse_args(argv)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("stage_a_run: stdin and stdout must be a terminal; nothing was created or run.", file=sys.stderr)
        return 2
    confirmations = load_confirmations()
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
    old = signal.signal(signal.SIGTERM, interrupt)
    try:
        return run(args.run_dir, confirmations)
    finally:
        signal.signal(signal.SIGTERM, old)
        os.unlink(os.path.join(args.run_dir, LOCK))


if __name__ == "__main__":
    sys.exit(main())
