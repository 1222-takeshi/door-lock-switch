"""Interactive Stage A runner (docs/STAGE_A_RUNNER.md, Issue #180).

  python3 tools/stage_a_run.py (--run-dir NEW | --resume DIR) [--restore-only] [--dry-run]

Runs the checklist, build checks, temporary and production uploads,
bounded captures, analysis and operator observations in one terminal.
Exit 0: complete (serial evidence only). Exit 1: unfinished or unknown upload.
Exit 2: refused or invalid. Exit 3: stopped. Exit 130: interrupted.
Tests: python3 tools/test_stage_a_run.py (synthetic, pseudo-terminal).
"""

import argparse
from dataclasses import dataclass
import importlib.util
import os
from pathlib import Path
import shlex
import signal
import sys

TOOLS = Path(__file__).resolve().parent
BENCH = str(TOOLS / "bench.sh")
U2_SECONDS, RESTORE_SECONDS, MAX_SECONDS = 180, 30, 600
MAX_ATTEMPTS = 3
PENDING = "BOARD MAY STILL CARRY THE 60 s BUILD"
CAPTURES = {"s3": ("u2", [str(TOOLS / "bench_log.py"), "u2"]),
            "s5": ("restore", [str(TOOLS / "restore_log.py")])}
SHUTDOWN = "switch off any servo power, unplug USB, disconnect external power and report."
# Load by path for isolated mode (-I) and avoid writing into the checkout.
_common_spec = importlib.util.spec_from_file_location("bench_runner", TOOLS / "bench_runner.py")
common = importlib.util.module_from_spec(_common_spec)
_previous = sys.dont_write_bytecode
try:
    sys.dont_write_bytecode = True
    _common_spec.loader.exec_module(common)
finally:
    sys.dont_write_bytecode = _previous

Halt, Interruption, Journal = common.Halt, common.Interruption, common.Journal
acquire_lock, port_problem = common.acquire_lock, common.port_problem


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


@dataclass
class Capture:
    step: str
    path: str
    attempt: int
    observation_only: bool
    end: str = ""
    digest: str = None
    status: int = None
    result: int = None
    observed: bool = False
    hazard: bool = False


class Stages:
    """Recover durable facts only. Port and confirmations belong to this session."""

    def __init__(self, journal, interruption, args, lock_fd):
        self.journal = journal
        self.interruption = interruption
        self.args = args
        self.lock_fd = lock_fd
        self.restore_pending = args.restore_only
        self.unknown_upload = False
        self.completed = []
        self.captures = {}
        self.starts = {"s2": 0, "s4": 0}
        self.attempts = {"s3": [], "s5": []}
        self.rehearsed = set()
        self.stopped = False

    def path(self, step, attempt):
        return str(self.args.run_dir / f"{CAPTURES[step][0]}-capture-{attempt:02}.txt")

    def recover(self, records):
        self.commit = records[0]["commit"]
        restore_only = False
        for r in records:
            event, step = r["event"], r["step"]
            if event in ("run_start", "resume"):
                restore_only |= r["restore_only"]
            elif event == "upload_started":
                self.starts[step] += 1
            elif event == "upload_done" and r["returncode"] == 0:
                # A crash between upload_done and step_done must never repeat it.
                self.completed.append(step)
            elif event == "rehearsal_done" and r["returncode"] == 0:
                self.rehearsed.add(step)
            elif event == "step_done" and step not in ("s0", "s2", "s4"):
                self.completed.append(step)
            elif event == "capture_started":
                attempts = self.attempts[step]
                if r["attempt"] != len(attempts) + 1 or r["path"] != self.path(step, r["attempt"]):
                    raise Halt(3, "Invalid capture attempt or path. Use the original directory.")
                attempts.append(Capture(step, r["path"], r["attempt"], r["observation_only"]))
            elif event in ("capture_done", "capture_abandoned", "capture_interrupted"):
                capture = self.attempts[step][-1]
                capture.end, capture.digest, capture.status = event, r["sha256"], r.get("returncode")
                if event == "capture_done" and (capture.status not in (0, 1) or not capture.digest):
                    self.stopped = True
            elif event == "analysis_done":
                capture = self.attempts[step][-1]
                capture.result = r["returncode"]
                if capture.result not in (0, 1, 2) or capture.result == 1 and capture.attempt == MAX_ATTEMPTS:
                    self.stopped = True
            elif event == "observation" and r["item"] in ("heat_or_smell", "buzzing", "motion") and r["answer"] == "yes":
                self.attempts[step][-1].hazard = True
                self.stopped = True
            elif event == "observed":
                self.attempts[step][-1].observed = True
            elif event == "port_lost" or event == "run_end" and r["outcome"] == "stopped":
                self.stopped = True

        self.restore_pending = bool(self.starts["s2"] or restore_only or self.args.restore_only) and "s5" not in self.completed
        if records[0]["dry_run"] != self.args.dry_run:
            raise Halt(2, "Real runs and dry-run rehearsals cannot be interchanged.")
        if restore_only and not self.args.restore_only:
            raise Halt(2, "Resume this directory with --restore-only.")
        if self.stopped and not self.args.restore_only:
            raise Halt(3, "Previous STOP. Re-inspect before using --restore-only.")
        if self.restore_pending:
            print(PENDING)

    def check_commit(self):
        if self.commit != common.head(TOOLS.parent):
            raise Halt(3, "HEAD differs from the recorded commit.")

    def verify(self):
        self.check_commit()
        for attempts in self.attempts.values():
            for capture in attempts:
                digest = self.hash_capture(capture.path)
                if not capture.end:
                    self.journal.append(capture.step, "capture_abandoned", path=capture.path, sha256=digest)
                    capture.end, capture.digest = "capture_abandoned", digest
                if digest != capture.digest or (digest is None and os.path.lexists(capture.path)):
                    raise Halt(3, f"Capture SHA-256 mismatch or unsafe path: {capture.path}")
                if (capture.end == "capture_done" and not self.stopped
                        and (not digest or not os.path.getsize(capture.path))):
                    raise Halt(3, "Capture failed or produced no output.")

    def reanalyze(self):
        for attempts in self.attempts.values():
            for c in attempts:
                if self.hash_capture(c.path) != c.digest:
                    raise Halt(3, f"Capture SHA-256 mismatch: {c.path}")
                if not c.digest or not os.path.getsize(c.path):
                    continue
                result = self.analyze(c.step, c.path, recheck=c.result is not None)
                if c.result is not None and result != c.result:
                    raise Halt(3, f"Analyzer result changed: {c.path}")
                # Restore-only may follow a previously recorded STOP. A new
                # STOP (even from an abandoned file) ends this session.
                if c.result is None or result == 2:
                    self.check_analysis(result, c.attempt)
                c.result = result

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
        env = dict(os.environ, BENCH_DRY_RUN="1") if self.args.dry_run else None
        return common.run_child(self.journal, self.interruption, self.lock_fd,
                                step, argv, runner="stage_a_run", env=env, capture=capture)

    def upload(self, step, command, build):
        if step in self.completed or step in self.rehearsed:
            return
        self.check_port(step)
        reason = None
        capture_step = "s3" if step == "s2" else "s5"
        if len(self.attempts[capture_step]) >= MAX_ATTEMPTS:
            raise Halt(3, "Capture limit reached.")
        if self.starts[step]:
            self.unknown_upload = True
            print(f"{step}: Upload outcome unknown.")
            if self.args.allow_reupload != step:
                if self.starts[step] < 2:
                    print(f"An explicit retry requires --allow-reupload {step} and a reason.")
                else:
                    print("Re-upload limit reached.")
                if self.interruption.ask("Take an observation capture only? (yes/no): ") == "yes":
                    self.capture(capture_step, observation_only=True)
                raise Halt(1, "Observation cannot establish upload success.")
            reason = self.interruption.ask(f"Type the reason for re-uploading {step}: ")
            if not reason or not reason.strip() or not reason.isprintable():
                raise Halt(2, "A nonempty reason is required.")
        argv = [BENCH, command, self.port]
        fqbn = os.environ.get("FQBN") or "esp32:esp32:esp32"
        print(f"{build} (FQBN={fqbn})\n{shlex.join(argv)}")
        typed = self.interruption.ask(f"{step}: Retype the full port name to proceed: ")
        self.check_port(step)
        if typed != self.port:
            self.journal.append(step, "port_refused", reason="port mismatch")
            raise Halt(2, "Port does not match the original name.")

        self.check_commit()
        if self.args.dry_run:
            self.journal.append(step, "rehearsal_started", argv=argv, fqbn=fqbn)
            status = self.child(step, argv)
            self.journal.append(step, "rehearsal_done", returncode=status)
            if status:
                raise Halt(1, "Rehearsal did not finish.")
            return

        self.restore_pending = True
        self.unknown_upload = True
        self.journal.append(step, "upload_started", argv=argv, fqbn=fqbn, restore_pending=True, reason=reason)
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
        with open(path, "rb") as data:
            self.captures[path] = common.hash_stream(data)
        return self.captures[path]

    def capture_once(self, step, path, attempt, seconds, observation_only):
        self.check_port(step)
        if os.path.lexists(path):
            raise Halt(3, f"Capture path already exists: {path}")
        print("If auto-reset is unavailable, press EN/reset once after capture starts.")
        argv = [sys.executable, str(TOOLS / "serial_capture.py"), "--port", self.port,
                "--out", path, "--seconds", str(seconds), "--reset"]
        self.journal.append(step, "capture_started", path=path, attempt=attempt, seconds=seconds,
                            observation_only=observation_only, restore_pending=self.restore_pending)
        try:
            status = self.child(step, argv, capture=True)
        except KeyboardInterrupt:
            self.journal.append(step, "capture_interrupted", path=path, sha256=self.hash_capture(path))
            raise
        digest = self.hash_capture(path)
        self.journal.append(step, "capture_done", path=path, returncode=status, sha256=digest)
        if status not in (0, 1) or digest is None or not os.path.getsize(path):
            raise Halt(3, "Capture failed or produced no output.")

    def analyze(self, step, path, recheck=False):
        result = self.child(step, [sys.executable, "-B", *CAPTURES[step][1], path])
        self.journal.append(step, "analysis_rechecked" if recheck else "analysis_done", path=path, returncode=result)
        return result

    @staticmethod
    def check_analysis(result, attempt):
        if result == 2:
            raise Halt(2, "Analyzer usage or input error.")
        if result not in (0, 1):
            raise Halt(3, "Analyzer stopped.")
        if result == 1 and attempt == MAX_ATTEMPTS:
            raise Halt(3, "Three capture attempts exhausted.")

    def capture(self, step, observation_only=False):
        attempts = self.attempts[step]
        if step in self.completed:
            return attempts[-1].path
        seconds = self.args.u2_seconds if step == "s3" else self.args.restore_seconds
        attempt = len(attempts)
        # A saved result may still need observations or a retry decision.
        # Never carry an observation-only result across a successful retry.
        saved = attempts[-1] if attempts else None
        if saved and (saved.end != "capture_done" or saved.observation_only or saved.hazard
                      or saved.status not in (0, 1) or saved.result not in (0, 1)):
            saved = None
        while True:
            if saved:
                path, result = saved.path, saved.result
            else:
                if attempt >= MAX_ATTEMPTS:
                    raise Halt(3, "Capture limit reached.")
                attempt += 1
                path = self.path(step, attempt)
                self.capture_once(step, path, attempt, seconds, observation_only)
                result = self.analyze(step, path)
            self.check_analysis(result, attempt)
            self.check_port(step)
            if not saved or not saved.observed:
                self.observe(step, path)
                self.journal.append(step, "observed", path=path)
            if observation_only:
                raise Halt(1, "Observation cannot establish upload success.")
            if result == 0:
                self.done(step)
                return path
            retry = self.interruption.ask(f"Retry {CAPTURES[step][0]} capture? (yes/no): ")
            self.journal.append(step, "retry", path=path, answer=retry)
            self.check_port(step)
            if retry != "yes":
                raise Halt(1, "Incomplete analysis.")
            saved = None

    def execute(self, confirmations, port):
        self.port = port
        checklist = [sys.executable, str(TOOLS / "stage_a_checklist.py")]
        for name in confirmations:
            checklist.extend(["--confirm", name])
        status = self.child("s0", checklist + ["--port", port])
        if status:
            raise Halt(2 if status == 2 else 3, "Checklist did not complete successfully.")
        self.done("s0")
        self.check_commit()
        self.reanalyze()
        retry = self.args.allow_reupload
        if retry and (self.starts[retry] != 1 or retry in self.completed):
            raise Halt(2, f"No eligible unknown upload or re-upload limit reached for {retry}.")
        if "s1" not in self.completed:
            for command in ("doctor", "u1"):
                if self.child("s1", [BENCH, command]):
                    raise Halt(3, f"Failed {command} check.")
            self.done("s1")
        if not self.args.restore_only:
            self.upload("s2", "u2", "Temporary 60 s build")
            if not self.args.dry_run:
                u2 = self.capture("s3")
        self.upload("s4", "flash-main", "Tracked production build (6 h timer)")
        if self.args.dry_run:
            print("Dry-run rehearsal complete. No upload, capture or restore established.")
            return
        restore = self.capture("s5")
        print("Serial evidence only. Prepare metadata separately and wait for review before Stage B.")
        if not self.args.restore_only:
            print(shlex.join(["python3", "tools/u2_packet.py", "meta.json", u2, restore]))

    def summary(self):
        if self.restore_pending:
            print(PENDING)
        if self.completed:
            print("Steps done:", ", ".join(self.completed))
        for path, digest in self.captures.items():
            print(f"{digest}  {path}")


def run(args, confirmations, interruption, lock_fd):
    journal = Journal(args.run_dir, bool(args.resume))
    stages = Stages(journal, interruption, args, lock_fd)
    try:
        if args.resume:
            records = journal.read()
            try:
                stages.recover(records)
            except (KeyError, TypeError, IndexError) as error:
                raise Halt(3, "Malformed run history.") from error
            try:
                stages.verify()
            except (Halt, OSError):
                journal.append("core", "run_end", outcome="stopped", restore_pending=stages.restore_pending)
                raise
            journal.append("core", "resume", restore_only=args.restore_only, restore_pending=stages.restore_pending)
        else:
            stages.commit = common.head(TOOLS.parent)
            journal.append("core", "run_start", commit=stages.commit, dry_run=args.dry_run,
                           restore_only=args.restore_only, restore_pending=stages.restore_pending)
        interruption.check()
        if args.dry_run:
            print("Dry-run rehearsal. Builds and prompts only. No flashing or serial monitoring.")
        else:
            print("Stage A includes real uploads. Close other serial monitors before starting.\n")
        for name, text in confirmations.items():
            print(f"{name}: {text}")
            answer = interruption.ask(f"Type '{name}' to confirm (anything else leaves it unconfirmed): ")
            interruption.check()
            ok = answer == name
            journal.append("core", "confirmation", item=name, confirmed=ok)
            if not ok:
                print(f"\nNOT CONFIRMED: {name}. Stopping; nothing was run.")
                journal.append("core", "run_end", outcome="unconfirmed", item=name, restore_pending=stages.restore_pending)
                return 1
        print("\nType the full port name. There is no default and none is selected for you (see: tools/bench.sh ports).")
        port = interruption.ask("Port: ")
        interruption.check()
        problem = "no input" if port is None else port_problem(port)
        if problem:
            journal.append("core", "port_refused", reason=problem)
            journal.append("core", "run_end", outcome="refused", restore_pending=stages.restore_pending)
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
    except Halt as error:
        print("STOPPED:" if error.status == 3 else "REFUSED:", error, file=sys.stderr)
        if error.status == 3:
            print(SHUTDOWN)
            if args.resume and not stages.restore_pending:
                print("Recovery integrity unverified.", PENDING)
        return error.status
    except KeyboardInterrupt:
        journal.append("core", "interrupted", restore_pending=stages.restore_pending)
        print("\nInterrupted.")
        if stages.unknown_upload:
            print("Upload outcome unknown.", SHUTDOWN)
        return 130
    finally:
        stages.summary()
        journal.close()


def refuse(args, message):
    print("stage_a_run:", message, file=sys.stderr)
    if args.resume or args.restore_only:
        print("State not verified.", PENDING, file=sys.stderr)
    return 2


def main(argv=None):
    ap = argparse.ArgumentParser(description="Interactive Stage A runner with real uploads.", allow_abbrev=False)
    directory = ap.add_mutually_exclusive_group(required=True)
    directory.add_argument("--run-dir", help="NEW directory for this run; an existing one is refused")
    directory.add_argument("--resume", metavar="DIR", help="recover from this run directory")
    ap.add_argument("--restore-only", action="store_true", help="skip temporary upload and U2 capture")
    ap.add_argument("--dry-run", action="store_true", help="rehearse builds and prompts without upload or monitor")
    ap.add_argument("--allow-reupload", choices=("s2", "s4"), action="append",
                    help="retry one unknown upload on resume")
    ap.add_argument("--u2-seconds", type=int, default=U2_SECONDS, help=f"U2 capture length (1-{U2_SECONDS})")
    ap.add_argument("--restore-seconds", type=int, default=RESTORE_SECONDS,
                    help=f"restore capture length (1-{RESTORE_SECONDS})")
    args = ap.parse_args(argv)
    if args.allow_reupload:
        if len(args.allow_reupload) != 1 or not args.resume or args.dry_run:
            return refuse(args, "--allow-reupload requires a real resume and exactly one step.")
        args.allow_reupload = args.allow_reupload[0]
        if args.restore_only and args.allow_reupload == "s2":
            return refuse(args, "Cannot retry s2 in restore-only mode.")
    if not (args.resume or args.run_dir):
        ap.error("give a nonempty directory name")
    args.run_dir = Path(args.resume or args.run_dir).absolute()
    if not (1 <= args.u2_seconds <= min(U2_SECONDS, MAX_SECONDS)
            and 1 <= args.restore_seconds <= min(RESTORE_SECONDS, MAX_SECONDS)):
        return refuse(args, "Capture durations must be positive and cannot exceed their defaults.")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return refuse(args, "stdin and stdout must be a terminal. Nothing was created or run.")
    if "BENCH_DRY_RUN" in os.environ and not args.dry_run:
        return refuse(args, "BENCH_DRY_RUN is set. Use --dry-run for rehearsal.")
    try:
        confirmations = load_confirmations()
    except OSError as error:
        return refuse(args, f"cannot load checklist confirmations: {error}")
    interruption = Interruption()
    handlers = {sig: signal.signal(sig, interruption.handle) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        if not args.resume:
            try:
                os.mkdir(args.run_dir, 0o700)
            except OSError as error:
                return refuse(args, f"cannot create new run directory {args.run_dir}: {error}")
        acquired = False
        try:
            with common.locked(args.run_dir, interruption, resume=args.resume, pending=PENDING) as lock_fd:
                acquired = True
                return run(args, confirmations, interruption, lock_fd)
        except KeyboardInterrupt:
            print("Interrupted.")
            status = 130
        except (Halt, OSError, ValueError, RecursionError) as error:
            status = error.status if isinstance(error, Halt) else (3 if acquired else 2)
            print("STOPPED:" if status == 3 else "REFUSED:", error, file=sys.stderr)
            if status == 3:
                print(SHUTDOWN)
        if args.resume or args.restore_only:
            print("Recovery incomplete.", PENDING)
        return status
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    sys.exit(main())
