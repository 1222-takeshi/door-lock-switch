"""Shared saved-file recorder for U4, U5 and U6."""

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from uuid import uuid4

from bench_runner import JOURNAL, Halt, Journal, directory_lock, fsync_dir, hash_stream, head


ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "u4-u6-session/1"
MODES = ("real", "synthetic")
PACKETS = {"U4": ("u4_packet.py", 1), "U5": ("u5_packet.py", 3), "U6": ("u6_packet.py", 2)}
RESTORE = ("pending", "unknown", "confirmed")
KINDS = ("text", "decimal", "integer", "choice")
OFFLINE_ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
IDENTIFIER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
MAX_DECIMAL_EXPONENT = 100
INTEGER = re.compile(r"[+-]?[0-9]+")
SHA256 = re.compile(r"[0-9a-f]{64}")
EVENT_KEYS = {"seq", "time", "step", "event"}
EVENT_FIELDS = {
    "resume": (),
    "pause": (),
    "stop": (),
    "restore": ("state",),
    "answer": ("role", "kind", "value"),
    "gate": ("role", "confirmed"),
    "attachment": ("role", "path", "sha256"),
    "output": ("role", "path", "sha256"),
    "packet": ("role", "path", "sha256", "inputs", "returncode"),
}


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def checked_path(path):
    path = Path(path).absolute()
    if path.anchor != "/" or ".." in path.parts:
        raise ValueError(f"Expected an unambiguous path without parent traversal: {path}")
    for part in (*reversed(path.parents), path):
        if part.is_symlink():
            raise ValueError(f"Refusing symlink: {part}")
    return path


@contextmanager
def saved_file(path, *, single_link=False):
    """Open a saved file without blocking on or opening a special file."""
    path = checked_path(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or (single_link and info.st_nlink != 1):
        raise ValueError(f"Expected a regular saved file: {path}")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        current = os.fstat(fd)
        if not os.path.samestat(info, current) or (single_link and current.st_nlink != 1):
            raise ValueError(f"File changed while opening: {path}")
        yield stream


def parse_answer(kind, raw, choices=()):
    if kind not in KINDS:
        raise ValueError(f"Unknown answer type: {kind}")
    value = raw.strip()
    if not value:
        return None
    if kind == "text" or (kind == "choice" and value in choices):
        return value
    if kind == "decimal" and DECIMAL.fullmatch(value):
        try:
            number = Decimal(value)
        except InvalidOperation as error:
            raise ValueError("Expected a finite decimal") from error
        # Absurd magnitudes would overflow later arithmetic or command lines and wedge the run.
        if number.is_finite() and abs(number.adjusted()) <= MAX_DECIMAL_EXPONENT:
            return number
        raise ValueError(f"Expected a finite decimal within 1e+/-{MAX_DECIMAL_EXPONENT}")
    if kind == "integer" and INTEGER.fullmatch(value):
        return int(value)
    expectation = ", ".join(choices) if kind == "choice" else kind
    raise ValueError(f"Expected {expectation}")


class Session:
    """Common operations for one checkout-bound run, while its lock is held."""

    def __init__(self, directory, checkout, journal, unit, mode):
        self.directory = directory
        self.checkout = checkout
        self.journal = journal
        self.unit = unit
        self.mode = mode
        self.answers = {}
        self.gates = {}
        self.files = {}
        self.restore_state = "not_required"
        self.paused = False
        self.stopped = False
        self.closed = False
        self.unpublished = []

    def _open(self):
        if self.closed:
            raise ValueError("Session must be reopened")

    def _collect(self):
        self._open()
        if self.stopped:
            raise ValueError("STOP is terminal for measurement collection")
        if self.paused:
            raise ValueError("Session is paused. Resume to collect answers")

    def _apply(self, event, fields):
        if event == "resume":
            self.paused = False
            self.gates.clear()
        elif event in ("pause", "stop"):
            if self.stopped:
                raise ValueError("STOP is terminal")
            self.paused = event == "pause"
            self.stopped = event == "stop"
        elif event == "restore":
            if fields["state"] not in RESTORE:
                raise ValueError("Invalid restore state")
            self.restore_state = fields["state"]
        else:
            role = fields["role"]
            if not matches(IDENTIFIER, role):
                raise ValueError("Invalid role")
            if event in ("answer", "gate"):
                self._collect()
                if event == "answer":
                    self.answers[role] = self._read_answer(fields["kind"], fields["value"])
                else:
                    if type(fields["confirmed"]) is not bool:
                        raise ValueError("Gate confirmation must be yes or no")
                    self.gates[role] = fields["confirmed"]
            else:
                path = self._artifact_path(fields["path"])
                if path in self.files or not matches(SHA256, fields["sha256"]):
                    raise ValueError("Repeated artifact path or invalid SHA-256")
                if event == "packet":
                    self._check_packet(fields)
                artifact = {**fields, "event": event}
                self._verify(path, artifact)
                self.files[path] = artifact

    @staticmethod
    def _read_answer(kind, value):
        if kind == "integer" and type(value) is int:
            return value
        if kind in ("text", "choice", "decimal") and isinstance(value, str):
            parsed = parse_answer(kind, value, (value,))
            if parsed is not None:
                return parsed
        raise ValueError("Invalid typed answer")

    def _artifact_path(self, value):
        pattern = re.compile(rf"{self.mode}-[0-9a-f]{{32}}-{IDENTIFIER.pattern}")
        if not matches(pattern, value):
            raise ValueError(f"Unsafe or wrong-mode artifact path: {value!r}")
        return Path(value)

    def _verify(self, path, fields):
        role = fields["role"]
        try:
            with saved_file(self.directory / path, single_link=True) as stream:
                if os.fstat(stream.fileno()).st_size == 0 and fields["event"] != "packet":
                    raise ValueError("empty file")
                if hash_stream(stream) != fields["sha256"]:
                    raise ValueError("SHA-256 changed")
        except (OSError, ValueError) as error:
            raise ValueError(f"{role} ({path}): {error}") from error

    def _check_packet(self, fields):
        inputs = fields["inputs"]
        if (type(fields["returncode"]) is not int or not isinstance(inputs, list)
                or len(inputs) != PACKETS[self.unit][1]):
            raise ValueError("Invalid packet result")
        seen = set()
        for pin in inputs:
            if not isinstance(pin, dict) or pin.keys() != {"path", "sha256"}:
                raise ValueError("Invalid packet input pin")
            name, digest = pin["path"], pin["sha256"]
            artifact = self.files.get(self._artifact_path(name))
            if name in seen or artifact is None or artifact["sha256"] != digest:
                raise ValueError(f"Invalid packet input pin: {name}")
            seen.add(name)

    def _replay(self, records):
        for record in records:
            index = record["seq"]
            try:
                kind = record["event"]
                stamp = datetime.fromisoformat(record["time"])
                if (type(index) is not int or stamp.utcoffset() != timezone.utc.utcoffset(None)
                        or stamp.isoformat(timespec="seconds") != record["time"]
                        or not matches(IDENTIFIER, record["step"])):
                    raise ValueError("Invalid sequence, step or UTC timestamp")
                fields = {k: v for k, v in record.items() if k not in EVENT_KEYS}
                if index == 1:
                    if record["step"] != "core":
                        raise ValueError("Invalid start step")
                else:
                    if fields.keys() != set(EVENT_FIELDS[kind]):
                        raise ValueError(f"Invalid fields for {kind}")
                    self._apply(kind, fields)
            except (KeyError, TypeError, ValueError) as error:
                raise Halt(2, f"Journal record {index}: {error}") from error
        for path in sorted(self.directory.iterdir()):
            if path.name == JOURNAL or Path(path.name) in self.files:
                continue
            if not stat.S_ISREG(path.lstat().st_mode):
                raise Halt(2, f"Unpublished path must be a regular file without a symlink: {path}")
            self.unpublished.append(path.name)

    def _record(self, step, event, **fields):
        self._open()
        if not matches(IDENTIFIER, step):
            raise ValueError("Invalid step")
        self._apply(event, fields)
        try:
            self.journal.append(step, event, timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                **fields)
        except BaseException:
            # An uncertain append requires a fresh journal read before any further write.
            self.closed = True
            raise

    def answer(self, step, role, kind, raw, *, choices=()):
        self._collect()
        value = parse_answer(kind, raw, choices)
        if value is not None:
            self._record(step, "answer", role=role, kind=kind,
                         value=str(value) if isinstance(value, Decimal) else value)
        return value

    def prompt(self, step, role, kind, label, *, choices=(), ask=input):
        self._collect()
        options = ", ".join((*choices, "/pause", "/stop"))
        try:
            raw = ask(f"{label} ({options}) ")
        except (EOFError, KeyboardInterrupt):
            raw = None
        if raw is None or raw.strip() == "/pause":
            self.pause(step)
        elif raw.strip() == "/stop":
            self.stop(step)
        else:
            return self.answer(step, role, kind, raw, choices=choices)

    def gate(self, step, role, confirmed):
        self._record(step, "gate", role=role, confirmed=confirmed)

    def restore(self, step, state):
        self._record(step, "restore", state=state)

    def pause(self, step="core"):
        self._record(step, "pause")

    def stop(self, step="core"):
        self._record(step, "stop")

    def _publish(self, step, role, name, source, event, **fields):
        self._open()
        if not all(matches(IDENTIFIER, item) for item in (step, role, name)):
            raise ValueError(f"{role}: invalid step, role or filename")
        path = Path(f"{self.mode}-{uuid4().hex}-{name}")
        with tempfile.NamedTemporaryFile(dir=self.directory, prefix=".unpublished-") as temp:
            shutil.copyfileobj(source, temp)
            temp.flush()
            if event != "packet":
                temp.seek(0)
                prefix = temp.read(1024)
                if not prefix:
                    raise ValueError(f"{role}: empty file")
                if self.mode == "real" and b"SYNTHETIC" in prefix:
                    raise ValueError(f"{role}: synthetic contents in a real run")
            temp.seek(0)
            digest = hash_stream(temp)
            os.fsync(temp.fileno())
            # Same-directory link publishes complete bytes without ever replacing a file.
            os.link(temp.name, self.directory / path, follow_symlinks=False)
        fsync_dir(self.directory)
        self._record(step, event, role=role, path=str(path), sha256=digest, **fields)
        return path

    def attach(self, step, role, path):
        path = Path(path)
        try:
            if self.mode == "real" and path.name.startswith("synthetic-"):
                raise ValueError("synthetic copy in a real run")
            name = re.sub(r"[^A-Za-z0-9_.-]", "_", path.name)
            with saved_file(path) as source:
                return self._publish(step, role, f"attachment-{name[:120]}", source, "attachment")
        except (OSError, ValueError) as error:
            raise ValueError(f"Attachment {role}: {error}") from error

    def publish(self, step, role, name, data):
        return self._publish(step, role, name, io.BytesIO(data), "output")

    def publish_json(self, step, role, name, data):
        synthetic = self.mode == "synthetic"
        if data.get("synthetic", synthetic) is not synthetic:
            raise ValueError(f"{role}: JSON synthetic flag conflicts with the session mode")
        payload = json.dumps({**data, "synthetic": synthetic}, allow_nan=False)
        return self.publish(step, role, name, (payload + "\n").encode())

    def run_packet(self, step, role, *inputs):
        """Run the unit's fixed offline packet tool on committed positional inputs."""
        self._open()
        script, count = PACKETS[self.unit]
        inputs = tuple(map(Path, inputs))
        if len(inputs) != count or len(set(inputs)) != count:
            raise ValueError(f"{script} requires {count} distinct committed input paths")
        pins = []
        for path in inputs:
            artifact = self.files.get(path)
            if artifact is None:
                raise ValueError(f"Expected a committed packet input: {path}")
            self._artifact_path(str(path))
            self._verify(path, artifact)
            pins.append({"path": str(path), "sha256": artifact["sha256"]})
        metadata_path = self.directory / inputs[0]
        with saved_file(metadata_path, single_link=True) as source:
            metadata = json.load(source)
        if not isinstance(metadata, dict) or metadata.get("synthetic") is not (self.mode == "synthetic"):
            raise ValueError("Packet synthetic flag conflicts with the session mode")
        tool = checked_path(self.checkout / "tools" / script)
        if not stat.S_ISREG(tool.lstat().st_mode):
            raise ValueError(f"Expected a regular offline tool: {tool}")
        result = subprocess.run([sys.executable, "-IB", str(tool), *(str(p) for p in inputs)],
                                cwd=self.directory, env=OFFLINE_ENV, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
        for path in inputs:
            self._verify(path, self.files[path])
        report = self._publish(step, role, "packet.txt", io.BytesIO(result.stdout), "packet",
                               inputs=pins, returncode=result.returncode)
        return report, result.returncode

    def report(self, *, answers=(), attachments=(), gates=()):
        self._open()
        missing = {role: "missing answer" for role in answers if role not in self.answers}
        copies = {item["role"]: (path, item) for path, item in self.files.items() if item["event"] == "attachment"}
        for role in attachments:
            if role in copies:
                self._verify(*copies[role])
            else:
                missing[role] = "missing attachment"
        missing.update((role, "unconfirmed gate") for role in gates if self.gates.get(role) is not True)
        packets = {item["role"]: item["returncode"] for item in self.files.values() if item["event"] == "packet"}
        return {"unit": self.unit, "mode": self.mode, "state": "stopped" if self.stopped else "unfinished",
                "paused": self.paused, "restore": self.restore_state, "missing": missing,
                "unpublished": list(self.unpublished), "packets": packets}


@contextmanager
def open_session(directory, *, unit=None, mode, resume=False, checkout=ROOT, notice=print):
    """Create a run or verify and resume a run with the requested identity."""
    if mode not in MODES or (unit not in tuple(PACKETS) and (unit is not None or not resume)):
        raise ValueError("Select a unit and a real or synthetic mode")
    checkout = checked_path(checkout)
    directory = checked_path(directory)
    if directory == checkout or checkout in directory.parents:
        raise ValueError("Run directory must be outside the checkout")
    identity = {"schema": SCHEMA, "mode": mode, "checkout": str(checkout), "commit": head(checkout, env=OFFLINE_ENV)}
    if not resume:
        directory.mkdir(mode=0o700)
        fsync_dir(directory.parent)

    def validate_start(record):
        nonlocal unit
        for key, expected in identity.items():
            if record.get(key) != expected:
                raise Halt(2, f"Journal {key} does not match this invocation")
        if (record.get("unit") not in tuple(PACKETS) or (unit is not None and record["unit"] != unit)
                or set(record) != {*identity, *EVENT_KEYS, "unit"}):
            raise Halt(2, "Invalid journal header or mismatched unit")
        unit = record["unit"]
        session.unit = unit

    with directory_lock(directory):
        checked_path(directory / JOURNAL)
        with closing(Journal(directory, resume=resume)) as journal:
            session = Session(directory, checkout, journal, unit, mode)
            try:
                if resume:
                    journal.read(validate_start=validate_start, validate_records=session._replay,
                                 newline_commit=True, report=notice)
                    session._record("core", "resume")
                else:
                    journal.append("core", "run_start", unit=unit, **identity,
                                   timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"))
                yield session
            finally:
                session.closed = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    location = parser.add_mutually_exclusive_group(required=True)
    location.add_argument("--run-dir", type=Path, metavar="NEW")
    location.add_argument("--resume", type=Path, metavar="DIR")
    parser.add_argument("--unit", choices=PACKETS, help="required for a new run")
    parser.add_argument("--mode", choices=MODES, required=True)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--pause", action="store_true", help="save an explicit pause")
    action.add_argument("--stop", action="store_true", help="end measurement collection permanently")
    action.add_argument("--restore", choices=RESTORE, help="record the operator's production restore status")
    args = parser.parse_args()
    try:
        with open_session(args.run_dir or args.resume, unit=args.unit, mode=args.mode,
                          resume=args.resume is not None, notice=lambda msg: print(msg, file=sys.stderr)) as session:
            if session.unit == "U4":
                from u4_session import record_u4

                report = record_u4(session, pause=args.pause, stop=args.stop, restore=args.restore)
            elif session.unit == "U5":
                from u5_session import record_u5

                report = record_u5(session, pause=args.pause, stop=args.stop, restore=args.restore)
            else:
                from u6_session import record_u6

                report = record_u6(session, pause=args.pause, stop=args.stop, restore=args.restore)
            print(json.dumps(report, indent=2))
            return {"handoff ready": 0, "unfinished": 1, "stopped": 3}[report["state"]]
    except (Halt, OSError, ValueError, RecursionError, subprocess.SubprocessError) as error:
        print(f"Recorder refused: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
