"""Run the Stage B (U3) session b0–b11 (docs/STAGE_B_RUNNER.md).

Check saved Stage A logs, gather typed gates, record the typed port, hand the
terminal to bench.sh for the production upload, take bounded captures with
five single taps and a USB power cycle, analyze them, collect observations
and print a summary. Resume a journaled run or rehearse with --dry-run.
Exit 0 complete (serial evidence only), 1 unfinished, 2 refused, 3 stopped,
130 interrupted.
"""

import argparse
from contextlib import ExitStack, closing
from dataclasses import dataclass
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
import tempfile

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


def check_prerequisites(journal, child, logs, expected, *, toolchain):
    if toolchain:
        for name, argv in (("preflight", python_tool("preflight.py")),
                           ("doctor", [str(TOOLS / "bench.sh"), "doctor"])):
            require_check(child("b1", argv, stdin=subprocess.DEVNULL), name)
    for (name, argv), (path, log) in zip(
            (("U2 analyzer", python_tool("bench_log.py", "u2", "-")),
             ("Restore analyzer", python_tool("restore_log.py", "-"))), logs):
        print(f"{name} reading {path}")
        sha256 = common.hash_stream(log)
        if path in expected and sha256 != expected[path]:
            raise Halt(3, f"Saved prerequisite log changed: {path}")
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
    argv = python_tool("stage_b_checklist.py", *flags)
    if session.args.dry_run:
        print("Rehearsing checklist confirmations.")
        require_check(session.child("b2", argv, stdin=subprocess.DEVNULL), "Stage B checklist")
        return
    if session.checklist:
        path, digest, status = session.checklist
        if session.hash_file(path) != digest:
            raise Halt(3, f"Checklist SHA-256 changed: {path}")
        require_check(status, "Stage B checklist")
        return  # The saved checklist is immutable. The operator still re-types every gate.
    run_dir, journal = session.args.run_dir, session.journal
    path = run_dir / CHECKLIST
    if os.path.lexists(path):
        raise Halt(3, f"Checklist path already exists: {path}")
    with tempfile.TemporaryFile(dir=run_dir) as transcript:
        status = session.child("b2", argv, stdin=subprocess.DEVNULL, transcript=transcript)
        transcript.seek(0)
        data = transcript.read()
    sha256 = hashlib.sha256(data).hexdigest()
    journal.append("b2", "checklist_prepared", path=str(path), sha256=sha256, returncode=status)
    with path.open("xb") as output:
        output.write(data)
        output.flush()
        os.fsync(output.fileno())
    common.fsync_dir(run_dir)
    journal.append("b2", "checklist", path=str(path), sha256=sha256, returncode=status)
    print(f"Checklist SHA-256 {sha256}  {path}")
    session.checklist = (str(path), sha256, status)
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


def record_port(session):
    interruption = session.interruption
    port = interruption.ask("Port: ")
    interruption.check()
    problem = "no input" if port is None else common.port_problem(port)
    if not problem and session.previous_port and port != session.previous_port:
        problem = "does not match the previously typed port"
    if problem:
        session.record("b3", "port_refused", reason=problem)
        raise Halt(2, f"PORT REFUSED: {problem}.")
    session.record("b3", "port_accepted", port=port)
    print(f"Recorded port path: {port}")
    return port


PENDING = "SERVO SUPPLY MAY STILL BE ON - SWITCH IT OFF"
MAX_ATTEMPTS = 3
TAP_SEGMENTS = ("t1", "t2", "t3", "t4", "t5")
CAPTURE_ORDER = ("boot", *TAP_SEGMENTS[:4], "cycle", "t5")
CAPTURE_STEPS = dict(zip(CAPTURE_ORDER, ("b5", "b7", "b7", "b7", "b7", "b8", "b9")))
COMBINED = "u3-combined-01.txt"
# Hazard answers of "yes" stop the run. Each tap segment asks all five; the
# servo-off segments (boot, cycle) ask the first three.
HAZARDS = (("heat_or_smell", "Any heat or an unusual smell"),
           ("buzzing", "Any buzzing, binding or the servo pushing against a stop"),
           ("motion", "Did the horn or anything else move when no tap was made"),
           ("repeat", "Did a press repeat after the button was released"),
           ("reset", "Did the ESP32 reset during a press"))
HAZARD_ITEMS = {item for item, _ in HAZARDS} | {"motion_after_switch_on"}
POWER_ON_WARNING = ("Never connect external 5 V to ESP32 5V, VIN or 3V3, and never feed the servo "
                    "from 3.3 V.\nSwitch the external 5 V servo supply ON now, immediately before the taps.")
TAP_RULES = ("Clear the swing, hands and cables. Keep fingers away from the horn. After the capture is "
             "running (wait about 3 s after launch), tap once for under a second. Do not hold the "
             "button. If anything looks wrong, switch the external 5 V off first.")


@dataclass
class Capture:
    path: str
    attempt: int
    end: str = ""
    status: int = None
    digest: str = None
    size: int = 0
    observed: bool = False


def concatenate(directory, name, sources, *, prepare=None, prepared=None):
    """Copy (path, sha256) sources, in order, into a NEW file; return its SHA-256.

    Each source is verified against its recorded hash before anything is
    written. A missing final newline is repaired in the copy only. If a
    journaled creation was interrupted, reuse the exact completed copy.
    """
    chunks = []
    for source, expected in sources:
        data = Path(source).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise Halt(3, f"Capture SHA-256 changed: {source}")
        chunks.append(data if not data or data.endswith(b"\n") else data + b"\n")
    path = directory / name
    contents = b"".join(chunks)
    digest = hashlib.sha256(contents).hexdigest()
    if prepared is not None and os.path.lexists(path):
        if (prepared != digest or path.is_symlink() or not path.is_file()
                or path.read_bytes() != contents):
            raise Halt(3, f"Prepared combined file SHA-256 changed: {path}")
        return digest
    if prepare is not None and not os.path.lexists(path):
        prepare(digest)
    with path.open("xb") as output:  # exclusive create: never overwrite
        output.write(contents)
        output.flush()
        os.fsync(output.fileno())
    common.fsync_dir(directory)
    return digest


class Session:
    """A U3 session with fresh typed confirmations and journaled progress."""

    def __init__(self, args, journal, interruption, lock_fd):
        self.args = args
        self.journal = journal
        self.interruption = interruption
        self.child = partial(common.run_child, journal, interruption, lock_fd, runner="stage_b_run")
        if args.dry_run:
            self.child = partial(self.child, env=dict(os.environ, BENCH_DRY_RUN="1"))
        self.commit = None
        self.port = None
        self.previous_port = None
        self.servo_pending = False
        self.upload_unknown = False
        self.upload_starts = 0
        self.stopped = False
        self.shutdown_done = False
        self.done = []
        self.accepted = {}  # segment -> (path, sha256), in the order captured
        self.excluded = []  # attempts kept on disk but not used in the combined file
        self.files = {}  # every saved file -> sha256, for the summary
        self.checklist = None
        self.checklist_prepared = None
        self.notes = {}
        self.combined = None
        self.combined_prepared = None
        self.captures = {segment: [] for segment in CAPTURE_ORDER}
        self.analyses = {}  # analyzed path -> recorded exit code
        self.partials = {}
        self.prerequisites = {}
        self.log_paths = []

    def record(self, step, event, **fields):
        if self.args.dry_run:
            event = f"rehearsal_{event}"
        self.journal.append(step, event, **fields)

    def capture_path(self, segment, attempt):
        return self.args.run_dir / f"u3-{segment}-{attempt:02}.txt"

    def recover(self, records):
        """Replay durable facts. An open capture or upload never counts as done."""
        start = records[0]
        self.commit = start["commit"]
        self.args.segment_seconds = start["segment_seconds"]
        if type(self.args.segment_seconds) is not int or not 1 <= self.args.segment_seconds <= 60:
            raise ValueError("invalid segment duration")
        self.log_paths = [Path(path) for path in start.get("logs", [])]
        by_path = {}
        for r in records:
            step, event = r["step"], r["event"]
            if "servo_power_pending" in r:
                self.servo_pending = r["servo_power_pending"]
            if event in ("step_done", "rehearsal_step_done") and step != "b4":
                self.mark_done(step)
            elif event == "rehearsal_done" and r["returncode"] == 0:
                self.mark_done("b4")
            elif event == "prerequisite_log":
                self.prerequisites[Path(r["path"])] = r["sha256"]
                self.stopped |= r["returncode"] not in (0, 2)
            elif event == "checklist":
                if r["path"] != str(self.args.run_dir / CHECKLIST):
                    raise ValueError("unexpected checklist path")
                self.checklist = (r["path"], r["sha256"], r["returncode"])
                self.files[r["path"]] = r["sha256"]
                self.stopped |= r["returncode"] not in (0, 2)
            elif event == "checklist_prepared":
                if r["path"] != str(self.args.run_dir / CHECKLIST):
                    raise ValueError("unexpected checklist path")
                self.checklist_prepared = (r["path"], r["sha256"], r["returncode"])
            elif event == "upload_started":
                if self.upload_starts >= 2 or "b4" in self.done:
                    raise ValueError("invalid upload attempt")
                self.upload_starts += 1
                self.upload_unknown = True
            elif event == "upload_done" and r["returncode"] == 0:
                self.upload_unknown = False
                self.mark_done("b4")
            elif event == "port_accepted":
                self.previous_port = r["port"]
            elif event == "port_replugged":
                self.previous_port = r["new"]
            elif event == "capture_started":
                segment = r["segment"]
                attempts = self.captures[segment]
                number = len(attempts) + 1
                limit = 1 if segment in TAP_SEGMENTS else MAX_ATTEMPTS
                if (number != r["attempt"] or number > limit or step != CAPTURE_STEPS[segment]
                        or r["path"] != str(self.capture_path(segment, number))):
                    raise ValueError("invalid capture attempt or path")
                capture = by_path[r["path"]] = Capture(r["path"], number)
                attempts.append(capture)
            elif event in ("capture_done", "capture_interrupted", "capture_abandoned"):
                capture = by_path[r["path"]]
                if capture.end:
                    raise ValueError("duplicate capture end")
                capture.end, capture.digest = event, r["sha256"]
                capture.status, capture.size = r.get("returncode"), r.get("size", 0)
            elif event == "combined_prepared":
                self.combined_prepared = r["sha256"]
            elif event in ("partial_saved", "combined_saved"):
                name = (f"u3-partial-{len(self.partials) + 1:02}.txt" if event == "partial_saved"
                        else COMBINED)
                path = r["path"]
                if path != str(self.args.run_dir / name) or path in self.files:
                    raise ValueError("invalid analysis file path")
                self.files[path] = r["sha256"]
                if event == "partial_saved":
                    self.partials[path] = step
                else:
                    self.combined = Path(path)
            elif event == "analysis_done":
                self.analyses[r["path"]] = r["returncode"]
                self.stopped |= r["returncode"] not in (0, 1, 2)
            elif event == "analysis_rechecked":
                self.stopped |= r["returncode"] != self.analyses[r["path"]]
            elif event == "observed":
                self.captures[r["segment"]][-1].observed = True
            elif event == "observation":
                item, answer = r["item"], r["answer"]
                if item in HAZARD_ITEMS:
                    self.stopped |= answer == "yes"
                if item == "first_press_direction" and answer and answer.strip():
                    self.notes[item] = answer
            elif event == "final_note" and r["value"] is not None:
                self.notes[r["item"]] = r["value"]
            elif event in ("stop", "port_lost", "rehearsal_port_lost") or (
                    event == "run_end" and r["outcome"] == "stopped"):
                self.stopped = True

        if self.args.dry_run and (by_path or self.upload_starts or self.files or self.analyses):
            raise ValueError("real evidence in a rehearsal journal")
        if not self.args.dry_run and records[-1]["event"] not in ("run_end", "interrupted"):
            self.servo_pending = True  # No controlled exit: the last action may have been lost.
        if not self.log_paths and len(self.prerequisites) == 2:
            self.log_paths = list(self.prerequisites)  # Older journals only record the checked logs.

    def verify_history(self):
        self.check_commit()
        if self.checklist is None and self.checklist_prepared:
            path, digest, status = self.checklist_prepared
            if os.path.lexists(path):
                if self.hash_file(path) != digest:
                    raise Halt(3, f"Prepared checklist SHA-256 changed: {path}")
                self.checklist = self.checklist_prepared
                self.files[path] = digest
                self.journal.append("b2", "checklist", path=path, sha256=digest, returncode=status)
                self.stopped |= status not in (0, 2)
        for segment, attempts in self.captures.items():
            for capture in attempts:
                path = capture.path
                digest = self.hash_file(path)
                if not capture.end:
                    if digest is None and os.path.lexists(path):
                        raise Halt(3, f"Unsafe capture path: {path}")
                    self.journal.append(CAPTURE_STEPS[segment], "capture_abandoned", path=path, sha256=digest)
                    capture.end, capture.digest = "capture_abandoned", digest
                if digest != capture.digest or (digest is None and os.path.lexists(path)):
                    raise Halt(3, f"Capture SHA-256 changed: {path}")
                if digest:
                    self.files[path] = digest
                if digest and (capture.end != "capture_done" or self.analyses.get(path) == 1):
                    self.excluded.append(path)
                if segment not in TAP_SEGMENTS and capture.end == "capture_done":
                    self.stopped |= (capture.status not in (0, 1) or not digest or not capture.size
                                     or (capture.attempt == MAX_ATTEMPTS and self.analyses.get(path) == 1))
        for path, digest in self.files.items():
            if self.hash_file(path) != digest:
                raise Halt(3, f"Saved file SHA-256 changed: {path}")

    def recheck_captures(self):
        for segment in CAPTURE_ORDER:
            for capture in self.captures[segment]:
                if capture.end != "capture_done" or not capture.size:
                    continue  # An interrupted or abandoned capture stays unanalyzed.
                if segment not in TAP_SEGMENTS:
                    path = capture.path
                    result = self.analysis_status(self.analyze(CAPTURE_STEPS[segment], segment,
                                                              ("restore_log.py",), path), "Restore analyzer")
                    if result == 1 and capture.attempt == MAX_ATTEMPTS:
                        raise Halt(3, f"Three {segment} capture attempts exhausted.")
                    if result == 0 and capture.observed:
                        self.accepted[segment] = (path, capture.digest)
                    elif result == 1 and path not in self.excluded:
                        self.excluded.append(path)
                elif capture.status == 0 and capture.observed:
                    self.accepted[segment] = (capture.path, capture.digest)
        for path, step in self.partials.items():
            self.analysis_status(self.analyze(step, "partial", ("bench_log.py", "u3"), path), "U3 analyzer")

    # ----- shared helpers -------------------------------------------------

    def step_done(self, step):
        self.interruption.check()
        if step not in self.done:
            self.record(step, "step_done", servo_power_pending=self.servo_pending)
            self.mark_done(step)

    def mark_done(self, step):
        if step not in self.done:
            self.done.append(step)

    def check_commit(self):
        if common.head(TOOLS.parent) != self.commit:
            raise Halt(3, "HEAD differs from the recorded commit.")

    def check_port(self, step):
        self.interruption.check()
        if not os.path.exists(self.port):
            self.record(step, "port_lost", port=self.port)
            raise Halt(3, f"Port {self.port} disappeared.")

    def gate(self, step, word, text, *, reference=False, servo=None):
        print(f"Rehearse only: {text}" if self.args.dry_run else text)
        if self.args.dry_run:
            servo = None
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
        self.record(step, "gate", item=word, confirmed=confirmed, **fields)
        if confirmed and servo is False:
            self.servo_pending = False
        if not confirmed:
            raise Halt(1, f"Gate {word} left unconfirmed.")

    def hash_file(self, path):
        if not os.path.isfile(path) or os.path.islink(path):
            return None
        with open(path, "rb") as data:
            return common.hash_stream(data)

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
        path = self.capture_path(segment, attempt)
        self.check_port(step)
        if os.path.lexists(path):
            raise Halt(3, f"Capture path already exists: {path}")
        self.check_commit()
        seconds = self.args.segment_seconds
        self.journal.append(step, "capture_started", segment=segment, attempt=attempt, path=str(path),
                            seconds=seconds, servo_power_pending=self.servo_pending)
        if segment in TAP_SEGMENTS:
            print(f"{segment}: capture runs {seconds} s and starts immediately; this is the only attempt. "
                  f"{TAP_RULES}")
        else:
            print(f"{segment}: capture runs {seconds} s with the servo supply off. "
                  "If auto-reset is unavailable, press EN/reset once after capture starts.")
        argv = python_tool("serial_capture.py", "--port", self.port, "--out", str(path),
                           "--seconds", str(seconds))
        if segment not in TAP_SEGMENTS:
            argv.append("--reset")
        try:
            status = self.child(step, argv, capture=True, stdin=subprocess.DEVNULL)
        except KeyboardInterrupt:
            digest = self.hash_file(path)
            if digest:
                self.files[str(path)] = digest
            self.journal.append(step, "capture_interrupted", path=str(path), sha256=digest)
            raise
        digest = self.hash_file(path)
        if digest:
            self.files[str(path)] = digest
        size = os.path.getsize(path) if digest else 0
        self.journal.append(step, "capture_done", segment=segment, attempt=attempt, path=str(path),
                            returncode=status, sha256=digest, size=size)
        return path, status, digest, size

    def analyze(self, step, name, argv, path):
        path = str(path)
        digest = self.files[path]
        if self.hash_file(path) != digest:
            raise Halt(3, f"Capture SHA-256 changed: {path}")
        self.check_commit()
        status = self.child(step, python_tool(*argv, str(path)), stdin=subprocess.DEVNULL)
        if self.hash_file(path) != digest:
            raise Halt(3, f"Capture SHA-256 changed: {path}")
        self.check_commit()
        previous = self.analyses.get(path)
        event = "analysis_done" if previous is None else "analysis_rechecked"
        self.journal.append(step, event, name=name, path=path, returncode=status)
        if previous is not None and previous != status:
            raise Halt(3, f"Analyzer result changed for {path}: {previous} to {status}.")
        self.analyses[path] = status
        return status

    def retryable(self, step, segment):
        """boot or cycle: up to three capture-only attempts, restore_log.py decides."""
        if segment in self.accepted:
            return
        saved = self.captures[segment]
        last = saved[-1] if saved and saved[-1].end == "capture_done" else None
        start = last.attempt if last else len(saved) + 1
        for attempt in range(start, MAX_ATTEMPTS + 1):
            if last and attempt == last.attempt:
                path, digest = last.path, last.digest
                result, observed = self.analyses[path], last.observed
            else:
                path, status, digest, size = self.capture_once(step, segment, attempt)
                if status not in (0, 1) or not digest or not size:
                    raise Halt(3, f"Capture {segment} failed or produced no output.")
                result = self.analysis_status(self.analyze(step, segment, ("restore_log.py",), path),
                                              "Restore analyzer")
                observed = False
            if result == 1 and attempt == MAX_ATTEMPTS:
                break
            self.check_commit()
            if not observed:
                self.observe(step, segment)
            if result == 0:
                self.accepted[segment] = (path, digest)
                return
            if str(path) not in self.excluded:
                self.excluded.append(str(path))
            retry = self.interruption.ask(f"Retry {segment} capture? (yes/no): ")
            self.journal.append(step, "retry", segment=segment, answer=retry)
            self.interruption.check()
            if retry != "yes":
                raise Halt(1, f"Incomplete {segment} analysis.")
        raise Halt(3, f"Three {segment} capture attempts exhausted.")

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
        if not self.args.dry_run and "b4" in self.done:
            return
        reason = None
        if self.upload_unknown:
            if not self.args.allow_reupload:
                message = ("Re-upload limit reached." if self.upload_starts >= 2 else
                           "An explicit retry requires --allow-reupload b4 and a reason.")
                raise Halt(1, f"Upload outcome unknown. No automatic retry. {message}")
            reason = self.interruption.ask("Type the reason for re-uploading b4: ")
            self.interruption.check()
            if not reason or not reason.strip() or not reason.isprintable():
                raise Halt(2, "A nonempty, printable reason is required.")
        self.check_port("b4")
        typed = self.interruption.ask("b4: Retype the full port name to proceed: ")
        self.check_port("b4")
        if typed != self.port:
            self.record("b4", "port_refused", reason="port mismatch")
            raise Halt(2, "Port does not match the typed name.")
        self.check_commit()
        argv = [str(TOOLS / "bench.sh"), "flash-main", self.port]
        print("b4: production upload. bench.sh asks for the typed confirmation word itself; "
              "this runner never types it.")
        if self.args.dry_run:
            self.journal.append("b4", "rehearsal_started", argv=argv)
            status = self.child("b4", argv)
            self.journal.append("b4", "rehearsal_done", returncode=status)
            if status:
                raise Halt(1, "Rehearsal did not finish.")
            self.step_done("b4")
            return
        self.upload_unknown = True
        self.journal.append("b4", "upload_started", argv=argv, reason=reason)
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
        if self.args.dry_run:
            return
        if self.yes_no(step, "servo-on", "motion_after_switch_on",
                       "Did anything move after the external 5 V was switched on") == "yes":
            raise Halt(3, "Something moved after switch-on.")

    def servo_off(self, step):
        self.gate(step, "servo-power-off", "Switch the external 5 V servo supply OFF now.", servo=False)

    def power_cycle(self):
        self.servo_off("b8")
        text = "Unplug USB, wait, then reconnect USB for board power only. Keep external 5 V off."
        print(f"Rehearse only: {text}" if self.args.dry_run else text)
        old = self.port
        port = self.interruption.ask("Port after replug (type the full name): ")
        self.interruption.check()
        problem = "no input" if port is None else common.port_problem(port)
        if problem:
            self.record("b8", "port_refused", reason=problem)
            raise Halt(2, f"PORT REFUSED: {problem}.")
        self.record("b8", "port_replugged", old=old, new=port, changed=port != old)
        self.port = port

    def finish(self, *, power_off=True):
        """b10 and b11. Returns the exit status."""
        self.verify_accepted()
        if self.combined is None:
            path = self.args.run_dir / COMBINED
            def prepare(digest):
                self.journal.append("b10", "combined_prepared", sha256=digest)

            sha256 = concatenate(self.args.run_dir, COMBINED, [self.accepted[s] for s in CAPTURE_ORDER],
                                 prepare=prepare, prepared=self.combined_prepared)
            self.files[str(path)] = sha256
            self.combined = path
            self.journal.append("b10", "combined_saved", path=str(path), sha256=sha256,
                                segments=list(CAPTURE_ORDER))
        print(f"Combined SHA-256 {self.files[str(self.combined)]}  {self.combined}")
        result = self.analysis_status(self.analyze("b10", "combined", ("bench_log.py", "u3"), self.combined),
                                      "U3 analyzer")
        if result == 0:
            self.step_done("b10")
        self.shutdown(power_off=power_off, notes=True)
        self.verify_accepted()
        if self.hash_file(self.combined) != self.files[str(self.combined)]:
            raise Halt(3, f"Combined SHA-256 changed: {self.combined}")
        self.step_done("b11")
        return result

    def shutdown(self, *, power_off=True, notes=False):
        if power_off:
            self.servo_off("b11")
        self.gate("b11", "power-down", "Unplug USB and disconnect all external power.")
        self.shutdown_done = True
        if not notes:
            return
        print("Type the final notes exactly as you want them recorded.")
        for item, question in (("supply", "Supply used"), ("photo", "Photo reference"),
                               ("video", "Video reference"), ("board_marking", "Board marking")):
            answer = self.interruption.ask(f"{question}: ")
            self.interruption.check()
            self.journal.append("b11", "final_note", item=item, value=answer)
            if answer is None:
                raise Halt(1, "Final notes interrupted by end of input.")
            self.notes[item] = answer

    def summary(self):
        if self.servo_pending:
            print(PENDING)
        if self.upload_unknown:
            print("Upload outcome unknown.")
        if self.done:
            print("Rehearsed steps:" if self.args.dry_run else "Steps done:",
                  ", ".join(sorted(self.done, key=lambda step: int(step[1:]))))
        if self.checklist:
            path, digest, _ = self.checklist
            print(f"Checklist: {path} {digest}")
        for path, digest in self.files.items():
            print(f"{digest}  {path}")
        if self.excluded:
            print("Excluded attempts (kept, not in the combined file):", ", ".join(self.excluded))
        if self.notes:
            print("Typed notes (operator reports, unverified; write the packet metadata by hand):")
            for item, value in self.notes.items():
                print(f"  {item}: {value}")


def entry(session, logs):
    check_prerequisites(session.journal, session.child, logs, session.prerequisites,
                        toolchain="b1" not in session.done or session.args.dry_run)
    session.check_commit()
    session.step_done("b1")
    confirm_gates(session)
    session.step_done("b2")
    print("Type the full port name. There is no default.")
    session.port = record_port(session)
    session.check_commit()
    session.step_done("b3")


def sequence(session):
    session.upload()
    if not session.args.dry_run:
        session.retryable("b5", "boot")
        session.verify_accepted()
    session.step_done("b5")
    session.servo_on("b6")
    session.step_done("b6")
    if not session.args.dry_run:
        for number, segment in enumerate(TAP_SEGMENTS[:4], 1):
            session.tap("b7", segment, number)
    session.step_done("b7")
    session.power_cycle()
    if not session.args.dry_run:
        session.retryable("b8", "cycle")
    session.step_done("b8")
    session.servo_on("b9")
    if not session.args.dry_run:
        session.tap("b9", "t5")
    session.step_done("b9")
    if session.args.dry_run:
        session.shutdown()
        session.step_done("b11")
        return 0
    return session.finish()


def resume(session):
    # Once power may be on, the first gate is always to turn it off.
    off = session.servo_pending
    session.journal.append("core", "resume", dry_run=session.args.dry_run, servo_power_pending=off)
    if off:
        print(PENDING)
        session.servo_off("core")
    session.verify_history()
    if session.stopped:
        print(f"Rehearse only: {SHUTDOWN}" if session.args.dry_run else SHUTDOWN)
        session.shutdown(power_off=not off)
        raise Halt(3, "Previous STOP. A new run is required.")
    if session.args.allow_reupload and (not session.upload_unknown or session.upload_starts != 1):
        raise Halt(2, "No eligible unknown upload or re-upload limit reached for b4.")
    session.recheck_captures()
    if all(segment in session.accepted for segment in CAPTURE_ORDER):
        return session.finish(power_off=not off)
    if any(session.captures[segment] for segment in TAP_SEGMENTS):
        print("Tap sequence already started. Start a new run for taps.")
        print(SHUTDOWN)
        session.shutdown(power_off=not off, notes=True)
        raise Halt(1, "Tap sequence unfinished.")
    session.step_done("b0")
    if len(session.log_paths) != 2:
        raise Halt(2, "The original prerequisite paths were not recorded. Start a new run.")
    with ExitStack() as stack:
        logs = [(path, open_saved_log(path, stack)) for path in session.log_paths]
        entry(session, logs)
    return sequence(session)


def run(args, journal, interruption, lock_fd, logs):
    session = Session(args, journal, interruption, lock_fd)
    if args.resume:
        def validate_start(start):
            if start.get("step") != "b0":
                raise Halt(3, "Missing Stage B run_start.")
            if start.get("dry_run", False) is not args.dry_run:
                if args.dry_run and start.get("dry_run", False) is False:
                    print(PENDING, "(state could not be established)")
                raise Halt(2, "Real runs and dry-run rehearsals cannot be interchanged.")

        try:
            session.recover(journal.read(validate_start=validate_start))
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise Halt(3, "Malformed Stage B journal. Use the original directory.") from error
    try:
        try:
            if args.dry_run:
                print("Dry-run rehearsal. Simulate the gates. No bench actions are needed.")
            if args.resume:
                status = resume(session)
            else:
                session.commit = common.head(TOOLS.parent)
                journal.append("b0", "run_start", commit=session.commit, segment_seconds=args.segment_seconds,
                               dry_run=args.dry_run, logs=[str(path) for path, _ in logs])
                session.step_done("b0")
                if not args.dry_run:
                    print("Stage B runner: upload and captures. Keep external servo power off until the "
                          "servo-power-on gate.")
                entry(session, logs)
                status = sequence(session)
            reason = "All steps done. Serial evidence only." if status == 0 else "U3 log sequence incomplete."
        except (Halt, OSError) as error:
            status = error.status if isinstance(error, Halt) else 3
            reason = str(error)
        if session.stopped and status == 1:
            status = 3
        if status == 3:
            journal.append("core", "stop", reason=reason)
        outcome = {0: "complete", 1: "unfinished", 2: "refused", 3: "stopped"}[status]
        if status == 0 and args.dry_run:
            outcome, reason = "rehearsed", "No upload, capture or physical result established."
        if status == 1 and session.upload_unknown:
            outcome = "unknown_upload"
        print(f"{outcome.upper().replace('_', ' ')}: {reason}")
        if session.servo_pending:
            print(PENDING)
        if status == 0 and not args.dry_run:
            print("Serial evidence only. Wiring, horn motion, heat and smell are the operator's typed "
                  "reports. Prepare the packet metadata by hand and wait for review.")
            print(shlex.join(["python3", "tools/u3_packet.py", "meta.json", str(session.combined)]))
        elif not session.shutdown_done and not args.dry_run:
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
        if not args.dry_run:
            print(SHUTDOWN)
        return 130
    finally:
        session.summary()


def refuse(message, *, pending=False):
    if pending:
        print(PENDING, "(state could not be established)")
    print(f"REFUSED: {message}", file=sys.stderr)
    return 2


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    directory = parser.add_mutually_exclusive_group(required=True)
    directory.add_argument("--run-dir", type=Path, help="new directory outside the checkout")
    directory.add_argument("--resume", type=Path, metavar="DIR", help="recover a run in its original directory")
    parser.add_argument("--u2-log", type=Path)
    parser.add_argument("--restore-log", type=Path)
    parser.add_argument("--segment-seconds", type=int, help="planned segment length for a new run (1–60, default 30)")
    parser.add_argument("--dry-run", action="store_true", help="rehearse gates and build without uploading or capturing")
    parser.add_argument("--allow-reupload", choices=("b4",), action="append", help="retry one unknown upload on resume")
    args = parser.parse_args(argv)
    refuse_request = partial(refuse, pending=bool(args.resume and not args.dry_run))
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return refuse_request("stdin and stdout must be a terminal.")
    if args.allow_reupload and (len(args.allow_reupload) != 1 or not args.resume or args.dry_run):
        return refuse_request("--allow-reupload b4 requires a real resume and may be specified once.")
    if "BENCH_DRY_RUN" in os.environ and not args.dry_run:
        return refuse_request("BENCH_DRY_RUN is set. Use --dry-run for rehearsal.")
    if args.resume:
        if args.u2_log or args.restore_log or args.segment_seconds is not None:
            return refuse_request("Resume uses the original logs and segment length.")
    else:
        if not (args.u2_log and args.restore_log):
            return refuse_request("A new run requires --u2-log and --restore-log.")
        if args.segment_seconds is None:
            args.segment_seconds = 30
        if not 1 <= args.segment_seconds <= 60:
            return refuse_request("--segment-seconds must be between 1 and 60.")
    args.run_dir = (args.resume or args.run_dir).absolute()
    interruption = common.Interruption()
    with ExitStack() as stack:
        try:
            if args.run_dir.resolve().is_relative_to(TOOLS.parent):
                return refuse_request("The run directory must be outside the checkout.")
            logs = None
            if not args.resume:
                paths = (args.u2_log.absolute(), args.restore_log.absolute())
                logs = [(path, open_saved_log(path, stack)) for path in paths]
        except (OSError, Halt, RuntimeError) as error:
            return refuse_request(error)
        for sig in (signal.SIGINT, signal.SIGTERM):
            stack.callback(signal.signal, sig, signal.signal(sig, interruption.handle))
        acquired = False
        try:
            if not args.resume:
                args.run_dir.mkdir(mode=0o700)
            pending = PENDING if not args.dry_run else "Verify the rehearsal directory."
            with common.locked(args.run_dir, interruption, resume=bool(args.resume), pending=pending) as lock_fd:
                acquired = True
                with closing(common.Journal(args.run_dir, resume=bool(args.resume))) as journal:
                    return run(args, journal, interruption, lock_fd, logs)
        except KeyboardInterrupt:
            print("\nInterrupted.")
            if not args.dry_run:
                print(PENDING, "(state could not be established)")
                print(SHUTDOWN)
            return 130
        except (OSError, Halt) as error:
            if not acquired or isinstance(error, Halt) and error.status == 2:
                return refuse_request(error)
            print(f"STOPPED: {error}", file=sys.stderr)
            if not args.dry_run:
                print(PENDING, "(state could not be established)")
                print(SHUTDOWN)
            return 3


if __name__ == "__main__":
    sys.exit(main())
