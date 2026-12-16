"""Run the Stage B (U3) session b0–b11 (docs/STAGE_B_RUNNER.md).

Check saved Stage A logs, gather typed gates, record the typed port, hand the
terminal to bench.sh for the production upload, take bounded captures with
five single taps and a USB power cycle, analyze them, collect observations
and print a summary. Resume and rehearsal (--dry-run) are not implemented.
Exit 0 complete (serial evidence only), 1 unfinished, 2 refused, 3 stopped,
130 interrupted.
"""

import argparse
from contextlib import ExitStack, closing
from functools import partial
import hashlib
import importlib.util
import os
from pathlib import Path
import shlex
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


def save_checklist(session, flags):
    run_dir, journal = session.args.run_dir, session.journal
    path = run_dir / CHECKLIST
    with path.open("x+b") as output:
        status = session.child("b2", python_tool("stage_b_checklist.py", *flags),
                               stdin=subprocess.DEVNULL, transcript=output)
        os.fsync(output.fileno())
        common.fsync_dir(run_dir)
        output.seek(0)
        sha256 = common.hash_stream(output)
    journal.append("b2", "checklist", path=str(path), sha256=sha256, returncode=status)
    print(f"Checklist SHA-256 {sha256}  {path}")
    session.checklist = f"{path} {sha256}"
    require_check(status, "Stage B checklist")


def confirm_gates(session):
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
        session.gate("b2", word, text, reference=flag == "photo-review")
        flags.append(f"--{flag}")
    session.gate("b2", "usb-only", "Reconnect USB for board power only. Keep external 5 V off.")
    save_checklist(session, flags)
    session.gate("b2", "u3-go", "Confirm the reviewer explicitly instructed you to start U3.", reference=True)


def record_port(journal, interruption):
    port = interruption.ask("Port: ")
    interruption.check()
    problem = "no input" if port is None else common.port_problem(port)
    if problem:
        journal.append("b3", "port_refused", reason=problem)
        raise Halt(2, f"PORT REFUSED: {problem}.")
    journal.append("b3", "port_accepted", port=port)
    print(f"Recorded port path: {port}")
    return port


PENDING = "SERVO SUPPLY MAY STILL BE ON - SWITCH IT OFF"
MAX_ATTEMPTS = 3
TAP_SEGMENTS = ("t1", "t2", "t3", "t4", "t5")
# Hazard answers of "yes" stop the run. Each tap segment asks all five; the
# servo-off segments (boot, cycle) ask the first three.
HAZARDS = (("heat_or_smell", "Any heat or an unusual smell"),
           ("buzzing", "Any buzzing, binding or the servo pushing against a stop"),
           ("motion", "Did the horn or anything else move when no tap was made"),
           ("repeat", "Did a press repeat after the button was released"),
           ("reset", "Did the ESP32 reset during a press"))
POWER_ON_WARNING = ("Never connect external 5 V to ESP32 5V, VIN or 3V3, and never feed the servo "
                    "from 3.3 V.\nSwitch the external 5 V servo supply ON now, immediately before the taps.")
TAP_RULES = ("Clear the swing, hands and cables. Keep fingers away from the horn. After the capture is "
             "running (wait about 3 s after launch), tap once for under a second. Do not hold the "
             "button. If anything looks wrong, switch the external 5 V off first.")


def concatenate(directory, name, sources):
    """Copy (path, sha256) sources, in order, into a NEW file; return its SHA-256.

    Each source is verified against its recorded hash before anything is
    written. A missing final newline is repaired in the copy only.
    """
    chunks = []
    for source, expected in sources:
        data = Path(source).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise Halt(3, f"Capture SHA-256 changed: {source}")
        chunks.append(data if not data or data.endswith(b"\n") else data + b"\n")
    path = directory / name
    with path.open("xb") as output:  # exclusive create: never overwrite
        for data in chunks:
            output.write(data)
        output.flush()
        os.fsync(output.fileno())
    common.fsync_dir(directory)
    with path.open("rb") as saved:
        return common.hash_stream(saved)


class Session:
    """One real U3 session. Nothing here is resumable: state lives in memory and the journal."""

    def __init__(self, args, journal, interruption, lock_fd):
        self.args = args
        self.journal = journal
        self.interruption = interruption
        self.child = partial(common.run_child, journal, interruption, lock_fd, runner="stage_b_run")
        self.commit = None
        self.port = None
        self.servo_pending = False
        self.upload_unknown = False
        self.shutdown_done = False
        self.done = []
        self.accepted = {}  # segment -> (path, sha256), in the order captured
        self.excluded = []  # attempts kept on disk but not used in the combined file
        self.files = {}  # every saved file -> sha256, for the summary
        self.checklist = None
        self.notes = {}
        self.combined = None

    # ----- shared helpers -------------------------------------------------

    def step_done(self, step):
        self.interruption.check()
        self.journal.append(step, "step_done", servo_power_pending=self.servo_pending)
        self.done.append(step)

    def check_commit(self):
        if common.head(TOOLS.parent) != self.commit:
            raise Halt(3, "HEAD differs from the recorded commit.")

    def check_port(self, step):
        self.interruption.check()
        if not os.path.exists(self.port):
            self.journal.append(step, "port_lost", port=self.port)
            raise Halt(3, f"Port {self.port} disappeared.")

    def gate(self, step, word, text, *, reference=False, servo=None):
        print(text)
        confirmed = self.interruption.ask(f"Type '{word}' to confirm: ") == word
        fields = {}
        if confirmed and reference:
            typed = self.interruption.ask("Reference text: ")
            confirmed = bool(typed and typed.strip())
            if confirmed:
                fields["reference"] = typed
        if confirmed and servo:
            self.servo_pending = True  # conservative: set before anything can interrupt
        self.interruption.check()
        if confirmed and servo is not None:
            fields["servo_power_pending"] = servo
        self.journal.append(step, "gate", item=word, confirmed=confirmed, **fields)
        if confirmed and servo is False:
            self.servo_pending = False
        if not confirmed:
            raise Halt(1, f"Gate {word} left unconfirmed.")

    def hash_file(self, path):
        if not os.path.isfile(path) or os.path.islink(path):
            return None
        with open(path, "rb") as data:
            digest = self.files[str(path)] = common.hash_stream(data)
        return digest

    def verify_accepted(self):
        self.check_commit()
        for segment, (path, digest) in self.accepted.items():
            if self.hash_file(path) != digest:
                raise Halt(3, f"Capture SHA-256 changed: {path}")

    @staticmethod
    def analysis_status(status, name):
        if status == 2:
            raise Halt(2, f"{name} exited 2 (usage or input error).")
        if status not in (0, 1):
            raise Halt(3, f"{name} exited {status}.")
        return status

    # ----- observations ---------------------------------------------------

    def yes_no(self, step, segment, item, question):
        while True:
            answer = self.interruption.ask(f"{question}? (yes/no): ")
            self.interruption.check()
            self.journal.append(step, "observation", segment=segment, item=item, answer=answer)
            if answer in ("yes", "no"):
                return answer
            if answer is None:
                raise Halt(1, "Observation interrupted by end of input.")
            print("Type yes or no.")

    def free_text(self, step, segment, item, question):
        while True:
            answer = self.interruption.ask(f"{question}: ")
            self.interruption.check()
            self.journal.append(step, "observation", segment=segment, item=item, answer=answer)
            if answer is None:
                raise Halt(1, "Observation interrupted by end of input.")
            if answer.strip():
                self.notes[item] = answer
                return
            print("An answer is required.")

    def hazards(self, step, segment, count):
        for item, question in HAZARDS[:count]:
            if self.yes_no(step, segment, item, question) == "yes":
                raise Halt(3, f"{question}? yes")

    def observe(self, step, segment):
        tap = segment in TAP_SEGMENTS
        self.hazards(step, segment, len(HAZARDS) if tap else 3)
        # Recorded only. The runner decides nothing from these answers.
        if tap:
            self.yes_no(step, segment, "horn_motion",
                        "Did the horn go to centre, swing to one side, hold and return")
            self.yes_no(step, segment, "led_blink", "Did the LED blink")
        elif segment == "cycle":
            self.yes_no(step, segment, "en_pressed", "Was EN pressed in this capture")
        if segment == "t1":
            self.free_text(step, segment, "first_press_direction",
                           "Which way did the first press turn the horn, viewed from the horn side")
        elif segment == "t5":
            self.yes_no(step, segment, "same_side_as_t1", "Was the t5 press on the same side as t1")
        self.journal.append(step, "observed", segment=segment)

    # ----- captures -------------------------------------------------------

    def capture_once(self, step, segment, attempt):
        path = self.args.run_dir / f"u3-{segment}-{attempt:02}.txt"
        self.check_port(step)
        if os.path.lexists(path):
            raise Halt(3, f"Capture path already exists: {path}")
        self.check_commit()
        seconds = self.args.segment_seconds
        if segment in TAP_SEGMENTS:
            print(f"{segment}: capture runs {seconds} s and starts immediately; this is the only attempt. "
                  f"{TAP_RULES}")
        else:
            print(f"{segment}: capture runs {seconds} s with the servo supply off. "
                  "If needed, press EN/reset once after capture starts.")
        argv = python_tool("serial_capture.py", "--port", self.port, "--out", str(path),
                           "--seconds", str(seconds))
        self.journal.append(step, "capture_started", segment=segment, attempt=attempt, path=str(path),
                            seconds=seconds, servo_power_pending=self.servo_pending)
        try:
            status = self.child(step, argv, capture=True, stdin=subprocess.DEVNULL)
        except KeyboardInterrupt:
            self.journal.append(step, "capture_interrupted", path=str(path), sha256=self.hash_file(path))
            raise
        digest = self.hash_file(path)
        size = os.path.getsize(path) if digest else 0
        self.journal.append(step, "capture_done", segment=segment, attempt=attempt, path=str(path),
                            returncode=status, sha256=digest, size=size)
        return path, status, digest, size

    def analyze(self, step, name, argv, path):
        status = self.child(step, python_tool(*argv, str(path)), stdin=subprocess.DEVNULL)
        self.journal.append(step, "analysis_done", name=name, path=str(path), returncode=status)
        return status

    def retryable(self, step, segment):
        """boot or cycle: up to three capture-only attempts, restore_log.py decides."""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            path, status, digest, size = self.capture_once(step, segment, attempt)
            if status not in (0, 1) or not digest or not size:
                raise Halt(3, f"Capture {segment} failed or produced no output.")
            result = self.analysis_status(self.analyze(step, segment, ("restore_log.py",), path),
                                          "Restore analyzer")
            if result == 1 and attempt == MAX_ATTEMPTS:
                raise Halt(3, f"Three {segment} capture attempts exhausted.")
            self.check_commit()
            self.observe(step, segment)
            if result == 0:
                self.accepted[segment] = (path, digest)
                return
            self.excluded.append(str(path))
            retry = self.interruption.ask(f"Retry {segment} capture? (yes/no): ")
            self.journal.append(step, "retry", segment=segment, answer=retry)
            self.interruption.check()
            if retry != "yes":
                raise Halt(1, f"Incomplete {segment} analysis.")

    def tap(self, step, segment, number=None):
        """One attempt only: a repeat would break the alternating tap sequence."""
        path, status, digest, size = self.capture_once(step, segment, 1)
        if status != 0 or not digest or not size:
            raise Halt(1, f"Tap capture {segment} is empty, missing or incomplete. Taps cannot be "
                          "repeated; start a new run.")
        self.accepted[segment] = (path, digest)
        if number is not None:  # cumulative copy, so a [lock] line or reset shows up at once
            copy = self.args.run_dir / f"u3-partial-{number:02}.txt"
            sha256 = concatenate(self.args.run_dir, copy.name, list(self.accepted.values()))
            self.files[str(copy)] = sha256
            self.journal.append(step, "partial_saved", path=str(copy), sha256=sha256,
                                segments=list(self.accepted))
            # Exit 1 is expected on a partial and never decides anything.
            self.analysis_status(self.analyze(step, "partial", ("bench_log.py", "u3"), copy), "U3 analyzer")
        self.check_commit()
        self.observe(step, segment)

    # ----- steps ----------------------------------------------------------

    def upload(self):
        self.check_port("b4")
        typed = self.interruption.ask("b4: Retype the full port name to proceed: ")
        self.check_port("b4")
        if typed != self.port:
            self.journal.append("b4", "port_refused", reason="port mismatch")
            raise Halt(2, "Port does not match the typed name.")
        self.check_commit()
        argv = [str(TOOLS / "bench.sh"), "flash-main", self.port]
        print("b4: production upload. bench.sh asks for the typed confirmation word itself; "
              "this runner never types it.")
        self.upload_unknown = True
        self.journal.append("b4", "upload_started", argv=argv)
        # Inherited terminal: the operator answers bench.sh directly.
        status = self.child("b4", argv)
        self.journal.append("b4", "upload_done", returncode=status,
                            outcome="unknown" if status else "completed")
        if status:
            raise Halt(1, "Upload outcome unknown. No automatic retry.")
        self.upload_unknown = False
        self.step_done("b4")

    def servo_on(self, step):
        self.gate(step, "servo-power-on", POWER_ON_WARNING, servo=True)
        if self.yes_no(step, "servo-on", "motion_after_switch_on",
                       "Did anything move after the external 5 V was switched on") == "yes":
            raise Halt(3, "Something moved after switch-on.")

    def servo_off(self, step):
        self.gate(step, "servo-power-off", "Switch the external 5 V servo supply OFF now.", servo=False)

    def power_cycle(self):
        self.servo_off("b8")
        print("Unplug USB, wait, then reconnect USB for board power only. Keep external 5 V off.")
        old = self.port
        port = self.interruption.ask("Port after replug (type the full name): ")
        self.interruption.check()
        problem = "no input" if port is None else common.port_problem(port)
        if problem:
            self.journal.append("b8", "port_refused", reason=problem)
            raise Halt(2, f"PORT REFUSED: {problem}.")
        self.journal.append("b8", "port_replugged", old=old, new=port, changed=port != old)
        self.port = port

    def finish(self):
        """b10 and b11. Returns the exit status."""
        self.verify_accepted()
        order = ("boot", *TAP_SEGMENTS[:4], "cycle", "t5")
        name = "u3-combined-01.txt"
        path = self.args.run_dir / name
        sha256 = concatenate(self.args.run_dir, name, [self.accepted[s] for s in order])
        self.files[str(path)] = sha256
        self.combined = path
        self.journal.append("b10", "combined_saved", path=str(path), sha256=sha256, segments=list(order))
        print(f"Combined SHA-256 {sha256}  {path}")
        result = self.analysis_status(self.analyze("b10", "combined", ("bench_log.py", "u3"), path),
                                      "U3 analyzer")
        if result == 0:
            self.step_done("b10")
        self.servo_off("b11")
        self.gate("b11", "power-down", "Unplug USB and disconnect all external power.")
        self.shutdown_done = True
        print("Type the final notes exactly as you want them recorded.")
        for item, question in (("supply", "Supply used"), ("photo", "Photo reference"),
                               ("video", "Video reference"), ("board_marking", "Board marking")):
            answer = self.interruption.ask(f"{question}: ")
            self.interruption.check()
            self.journal.append("b11", "final_note", item=item, value=answer)
            if answer is None:
                raise Halt(1, "Final notes interrupted by end of input.")
            self.notes[item] = answer
        self.step_done("b11")
        return result

    def summary(self):
        if self.servo_pending:
            print(PENDING)
        if self.upload_unknown:
            print("Upload outcome unknown.")
        if self.done:
            print("Steps done:", ", ".join(self.done))
        if self.checklist:
            print(f"Checklist: {self.checklist}")
        for path, digest in self.files.items():
            print(f"{digest}  {path}")
        if self.excluded:
            print("Excluded attempts (kept, not in the combined file):", ", ".join(self.excluded))
        if self.notes:
            print("Typed notes (operator reports, unverified; write the packet metadata by hand):")
            for item, value in self.notes.items():
                print(f"  {item}: {value}")


def entry(session, logs):
    """b0 is journaled by run(); b1-b3 as before."""
    journal, interruption = session.journal, session.interruption
    check_prerequisites(journal, session.child, logs)
    session.check_commit()
    session.step_done("b1")
    confirm_gates(session)
    session.step_done("b2")
    print("Type the full port name. There is no default.")
    session.port = record_port(journal, interruption)
    session.check_commit()
    session.step_done("b3")


def sequence(session):
    session.upload()
    session.retryable("b5", "boot")
    session.step_done("b5")
    session.servo_on("b6")
    session.step_done("b6")
    for number, segment in enumerate(TAP_SEGMENTS[:4], 1):
        session.tap("b7", segment, number)
    session.step_done("b7")
    session.power_cycle()
    session.retryable("b8", "cycle")
    session.step_done("b8")
    session.servo_on("b9")
    session.tap("b9", "t5")
    session.step_done("b9")
    return session.finish()


def run(args, journal, interruption, lock_fd, logs):
    session = Session(args, journal, interruption, lock_fd)
    try:
        try:
            session.commit = common.head(TOOLS.parent)
            journal.append("b0", "run_start", commit=session.commit, segment_seconds=args.segment_seconds)
            session.step_done("b0")
            print("Stage B runner: upload and captures. Resume and rehearsal are not implemented. "
                  "Keep external servo power off until the servo-power-on gate.")
            entry(session, logs)
            status = sequence(session)
            reason = ("All steps done. Serial evidence only." if status == 0 else
                      "U3 log sequence incomplete.")
        except (Halt, OSError) as error:
            status = error.status if isinstance(error, Halt) else 3
            reason = str(error)
        outcome = {0: "complete", 1: "unfinished", 2: "refused", 3: "stopped"}[status]
        if status == 1 and session.upload_unknown:
            outcome = "unknown_upload"
        print(f"{outcome.upper().replace('_', ' ')}: {reason}")
        if session.servo_pending:
            print(PENDING)
        if status == 0:
            print("Serial evidence only. Wiring, horn motion, heat and smell are the operator's typed "
                  "reports. Prepare the packet metadata by hand and wait for review.")
            print(shlex.join(["python3", "tools/u3_packet.py", "meta.json", str(session.combined)]))
        elif not session.shutdown_done:
            print(SHUTDOWN)
            if status in (1, 3):
                answer = interruption.ask("Type 'servo-power-off' to record shutdown, or press Enter to skip: ")
                if answer == "servo-power-off":
                    session.servo_pending = False
                    journal.append("core", "shutdown_confirmation", item=answer, servo_power_pending=False)
        interruption.check()
        journal.append("core", "run_end", outcome=outcome, servo_power_pending=session.servo_pending)
        return status
    except KeyboardInterrupt:
        journal.append("core", "interrupted", servo_power_pending=session.servo_pending,
                       upload_unknown=session.upload_unknown)
        print("\nInterrupted.")
        if session.upload_unknown:
            print("Upload outcome unknown.")
        if session.servo_pending:
            print(PENDING)
        print(SHUTDOWN)
        return 130
    finally:
        session.summary()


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
            print(PENDING, "(state could not be established)")
            print(SHUTDOWN)
            return 3


if __name__ == "__main__":
    sys.exit(main())
