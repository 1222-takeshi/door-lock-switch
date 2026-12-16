"""Run the unfinished Stage B entry steps b0–b3 (docs/STAGE_B_RUNNER.md).

Check saved Stage A logs, gather typed gates, save the checklist and record
the explicitly typed port. Exit 1 at the boundary before upload.
"""

import argparse
from contextlib import ExitStack, closing
from functools import partial
import importlib.util
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent
CHECKLIST = "stage-b-checklist-01.txt"
SHUTDOWN = ("1. switch the external 5 V servo supply OFF. 2. unplug USB. "
            "3. disconnect external power. Then report.")


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        spec.loader.exec_module(module)
        return module
    finally:
        sys.dont_write_bytecode = previous


common = load_tool("bench_runner")
Halt = common.Halt


def python_tool(name, *args):
    return [sys.executable, "-I", "-Bu", str(TOOLS / name), *args]


def open_saved_log(path, stack):
    # Refuse special files and symlinks before checking prerequisites. Verify
    # the opened descriptor too, so replacing the path cannot redirect reads.
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise Halt(2, f"Expected a regular saved log without a symlink: {path}")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    stack.callback(os.close, fd)
    if not os.path.samestat(info, os.fstat(fd)):
        raise Halt(2, f"Saved log changed while opening: {path}")
    return stack.enter_context(os.fdopen(fd, "rb", buffering=0, closefd=False))


def require_check(status, name):
    if status:
        raise Halt(2 if status == 2 else 3, f"{name} exited {status}.")


def check_prerequisites(journal, child, logs):
    for name, argv in (("preflight", python_tool("preflight.py")),
                       ("doctor", [str(TOOLS / "bench.sh"), "doctor"])):
        require_check(child("b1", argv, stdin=subprocess.DEVNULL), name)
    for (name, argv), (path, log) in zip(
            (("U2 analyzer", python_tool("bench_log.py", "u2", "-")),
             ("Restore analyzer", python_tool("restore_log.py", "-"))), logs):
        print(f"{name} reading {path}")
        sha256 = common.hash_stream(log)
        log.seek(0)
        # The analyzer reads the same regular file descriptor that was hashed.
        status = child("b1", argv, stdin=log)
        log.seek(0)
        if (common.hash_stream(log) != sha256
                or not os.path.samestat(path.lstat(), os.fstat(log.fileno()))):
            raise Halt(3, f"Saved prerequisite log changed: {path}")
        journal.append("b1", "prerequisite_log", path=str(path), sha256=sha256, returncode=status)
        require_check(status, name)


def gate(journal, interruption, word, text, *, reference=False):
    print(text)
    confirmed = interruption.ask(f"Type '{word}' to confirm: ") == word
    fields = {}
    if confirmed and reference:
        typed = interruption.ask("Reference text: ")
        confirmed = bool(typed and typed.strip())
        if confirmed:
            fields["reference"] = typed
    interruption.check()
    journal.append("b2", "gate", item=word, confirmed=confirmed, **fields)
    if not confirmed:
        raise Halt(1, f"Gate {word} left unconfirmed.")


def save_checklist(run_dir, journal, child, flags):
    path = run_dir / CHECKLIST
    with path.open("x+b") as output:
        status = child("b2", python_tool("stage_b_checklist.py", *flags),
                       stdin=subprocess.DEVNULL, transcript=output)
        os.fsync(output.fileno())
        common.fsync_dir(run_dir)
        output.seek(0)
        sha256 = common.hash_stream(output)
    journal.append("b2", "checklist", path=str(path), sha256=sha256, returncode=status)
    print(f"Checklist SHA-256 {sha256}  {path}")
    require_check(status, "Stage B checklist")


def confirm_gates(run_dir, journal, interruption, child):
    wording = dict(load_tool("stage_b_checklist").ITEMS)
    instructions = {
        "u2-pass": "Read the U2 record and photos before confirming.",
        "production-restored": "Confirm that Stage A's flash-main finished and boot and sleep were verified.",
        "power-off-rewiring": "Confirm all power is now off: USB unplugged and external 5 V disconnected.",
        "resistors": "Re-inspect the bench against the reviewed photo. Any wiring change needs a new review and run.",
    }
    flags = []
    for flag in ("u2-pass", "production-restored", "photo-review", "power-off-rewiring",
                 "resistors", "button", "servo-leads", "common-ground", "external-5v-off"):
        word = "power-off" if flag == "power-off-rewiring" else flag
        text = wording[flag]
        if flag in instructions:
            text += "\n" + instructions[flag]
        gate(journal, interruption, word, text, reference=flag == "photo-review")
        flags.append(f"--{flag}")
    gate(journal, interruption, "usb-only", "Reconnect USB for board power only. Keep external 5 V off.")
    save_checklist(run_dir, journal, child, flags)
    gate(journal, interruption, "u3-go", "Confirm the reviewer explicitly instructed you to start U3.",
         reference=True)


def record_port(journal, interruption):
    port = interruption.ask("Port: ")
    interruption.check()
    problem = "no input" if port is None else common.port_problem(port)
    if problem:
        journal.append("b3", "port_refused", reason=problem)
        raise Halt(2, f"PORT REFUSED: {problem}.")
    journal.append("b3", "port_accepted", port=port)
    print(f"Recorded port path: {port}")


def run(args, journal, interruption, lock_fd, logs):
    child = partial(common.run_child, journal, interruption, lock_fd, runner="stage_b_run")
    done = []

    def step_done(step):
        interruption.check()
        journal.append(step, "step_done")
        done.append(step)

    def check_commit():
        if common.head(TOOLS.parent) != commit:
            raise Halt(3, "HEAD differs from the recorded commit.")

    try:
        try:
            commit = common.head(TOOLS.parent)
            journal.append("b0", "run_start", commit=commit, core_only=True, segment_seconds=args.segment_seconds)
            step_done("b0")
            print("Stage B runner UNFINISHED: entry steps b0–b3 only. Keep external servo power off.")
            check_prerequisites(journal, child, logs)
            check_commit()
            step_done("b1")
            confirm_gates(args.run_dir, journal, interruption, child)
            step_done("b2")
            print("Type the full port name. There is no default.")
            record_port(journal, interruption)
            check_commit()
            step_done("b3")
            status, reason = 1, "Entry steps complete. The session ends before upload."
        except (Halt, OSError) as error:
            status = error.status if isinstance(error, Halt) else 3
            reason = str(error)
        outcome = {1: "unfinished", 2: "refused", 3: "stopped"}[status]
        print(f"{outcome.upper()}: {reason}")
        print(SHUTDOWN)
        if status in (1, 3):
            answer = interruption.ask("Type 'servo-power-off' to record shutdown, or press Enter to skip: ")
            if answer == "servo-power-off":
                journal.append("core", "shutdown_confirmation", item=answer)
        interruption.check()
        journal.append("core", "run_end", outcome=outcome)
        return status
    except KeyboardInterrupt:
        journal.append("core", "interrupted")
        print("\nInterrupted.", SHUTDOWN)
        return 130
    finally:
        if done:
            print("Steps done:", ", ".join(done))


def refuse(message):
    print(f"REFUSED: {message}", file=sys.stderr)
    return 2


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--run-dir", type=Path, required=True, help="new directory outside the checkout")
    parser.add_argument("--u2-log", type=Path, required=True)
    parser.add_argument("--restore-log", type=Path, required=True)
    parser.add_argument("--segment-seconds", type=int, default=30, help="planned segment length (1–60)")
    args = parser.parse_args(argv)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return refuse("stdin and stdout must be a terminal.")
    if not 1 <= args.segment_seconds <= 60:
        return refuse("--segment-seconds must be between 1 and 60.")
    if "BENCH_DRY_RUN" in os.environ:
        return refuse("BENCH_DRY_RUN is set. Rehearsal support is pending.")
    args.run_dir = args.run_dir.absolute()
    interruption = common.Interruption()
    with ExitStack() as stack:
        try:
            if args.run_dir.resolve().is_relative_to(TOOLS.parent):
                return refuse("The run directory must be outside the checkout.")
            paths = (args.u2_log.absolute(), args.restore_log.absolute())
            logs = [(path, open_saved_log(path, stack)) for path in paths]
        except (OSError, Halt, RuntimeError) as error:
            return refuse(error)
        for sig in (signal.SIGINT, signal.SIGTERM):
            stack.callback(signal.signal, sig, signal.signal(sig, interruption.handle))
        acquired = False
        try:
            args.run_dir.mkdir(mode=0o700)
            with common.locked(args.run_dir, interruption) as lock_fd:
                acquired = True
                with closing(common.Journal(args.run_dir)) as journal:
                    return run(args, journal, interruption, lock_fd, logs)
        except (OSError, Halt) as error:
            if not acquired:
                return refuse(error)
            print(f"STOPPED: {error}", file=sys.stderr)
            print(SHUTDOWN)
            return 3


if __name__ == "__main__":
    sys.exit(main())
