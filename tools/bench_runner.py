"""Journal, lock and process handling shared by the interactive bench runners."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
import shlex
import signal
import stat
import subprocess
import sys
import time

JOURNAL, LOCK = "journal.jsonl", "run.lock"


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


def lock_owner(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 16:
        raise Halt(2, "Invalid run.lock.")
    pid = path.read_bytes().removesuffix(b"\n")
    if not pid.isdigit() or pid.startswith(b"0") or not 0 < int(pid) < 2**31:
        raise Halt(2, "Invalid PID in run.lock.")
    return info.st_dev, info.st_ino, info.st_ctime_ns, int(pid)


def stale_lock(path):
    owner = lock_owner(path)
    try:
        os.kill(owner[-1], 0)
    except ProcessLookupError:
        return owner
    except PermissionError:
        pass
    raise Halt(2, "Runner PID still exists or cannot be checked.")


@contextmanager
def directory_lock(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield fd
    finally:
        os.close(fd)


@contextmanager
def locked(directory, interruption, *, resume=False, pending=None):
    # Serialize stale-lock decisions too. A second runner must never unlink
    # the first one's new lock after waiting at a prompt.
    path = directory / LOCK
    with directory_lock(directory) as fd:
        if resume and os.path.lexists(path):
            owner = stale_lock(path)
            print("State not yet verified.", pending)
            answer = interruption.ask(f"Stale run.lock (PID {owner[-1]}). Verify cleanup and confirm "
                                      "nothing else is using the port. Remove stale lock? (yes/no): ")
            interruption.check()
            if answer != "yes" or stale_lock(path) != owner:
                raise Halt(2, "Stale lock removal declined or lock changed.")
            path.unlink()
        acquire_lock(directory)
        owner = lock_owner(path)
        try:
            yield fd
        finally:
            if lock_owner(path) == owner:
                path.unlink()
                fsync_dir(directory)


class Journal:
    """Fsync each record. Chain checksums to detect accidental edits and gaps."""

    def __init__(self, run_dir, resume=False):
        self.seq = 0
        self.checksum = ""
        flags = os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK
        if not resume:
            flags |= os.O_CREAT | os.O_EXCL
        self.fd = os.open(os.path.join(run_dir, JOURNAL), flags, 0o600)
        info = os.fstat(self.fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            self.close()
            raise Halt(3, "Journal must be a regular file with one link.")
        if not resume:
            fsync_dir(run_dir)

    def digest(self, record):
        data = json.dumps(record, sort_keys=True).encode()
        return hashlib.sha256(self.checksum.encode() + data).hexdigest()

    def read(self, *, validate_start=None, validate_records=None, newline_commit=False,
             report=print):
        records = []
        torn_offset = None
        missing_newline = False
        with os.fdopen(self.fd, "rb", closefd=False) as stream:
            for line in stream:
                if newline_commit and not line.endswith(b"\n"):
                    torn_offset = stream.tell() - len(line)
                    break
                try:
                    record = json.loads(line.decode())
                except (UnicodeError, json.JSONDecodeError):
                    if not records or line.endswith(b"\n"):
                        raise Halt(3, f"Malformed journal line {self.seq + 1}.")
                    torn_offset = stream.tell() - len(line)
                    break
                if not isinstance(record, dict) or record.get("seq") != self.seq + 1:
                    raise Halt(3, f"Invalid journal sequence at record {self.seq + 1}.")
                checksum = record.pop("checksum", None)
                if checksum != self.digest(record):
                    raise Halt(3, f"Invalid journal checksum at record {self.seq + 1}.")
                if newline_commit and line != self.encode({**record, "checksum": checksum}):
                    raise Halt(3, f"Invalid journal encoding at record {self.seq + 1}.")
                if not records:
                    if record.get("event") != "run_start":
                        raise Halt(3, "Missing run_start.")
                    if validate_start is not None:
                        validate_start(record)
                self.checksum = checksum
                self.seq += 1
                records.append(record)
                missing_newline = not line.endswith(b"\n")
        if not records:
            raise Halt(3, "Missing run_start.")
        if validate_records is not None:
            validate_records(records)
        if torn_offset is not None:
            report("Ignoring torn final journal record.")
            os.ftruncate(self.fd, torn_offset)
            os.fsync(self.fd)
        elif missing_newline:
            report("Repairing torn final newline after a complete journal record.")
            os.write(self.fd, b"\n")
            os.fsync(self.fd)
        return records

    @staticmethod
    def encode(record):
        return (json.dumps(record, sort_keys=True) + "\n").encode()

    def append(self, step, event, *, timestamp=None, **fields):
        self.seq += 1
        record = {"seq": self.seq, "time": timestamp or time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                  "step": step, "event": event, **fields}
        self.checksum = record["checksum"] = self.digest(record)
        data = self.encode(record)
        if os.write(self.fd, data) != len(data):
            raise OSError("short journal write")
        os.fsync(self.fd)

    def close(self):
        os.close(self.fd)


def head(root, *, env=None):
    try:
        commit = subprocess.check_output(["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],
                                         timeout=10, text=True, env=env).strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise Halt(3, "Cannot determine HEAD.") from error
    if not commit:
        raise Halt(3, "Empty HEAD.")
    return commit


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


def stop_child(child, received, runner):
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
        print(f"{runner}: child PID {child.pid} has not exited after SIGKILL", file=sys.stderr)


class Halt(Exception):
    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status


def show_transcript(transcript, offset):
    # Read without disturbing the child's write offset on the shared descriptor.
    while data := os.pread(transcript.fileno(), 65536, offset):
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
        offset += len(data)
    return offset


def run_child(journal, interruption, lock_fd, step, argv, *, runner,
              env=None, capture=False, stdin=None, transcript=None):
    print(f"{step}: {shlex.join(argv)}", flush=True)
    journal.append(step, "child_started", argv=argv)
    interruption.check()
    try:
        # The runner stays in the foreground to receive Ctrl-C and can signal
        # the entire isolated child group.
        child = subprocess.Popen(argv, start_new_session=True, env=env,
                                 pass_fds=(lock_fd,), stdin=stdin, stdout=transcript)
    except OSError as error:
        journal.append(step, "child_launch_failed", error=str(error))
        interruption.check()
        raise Halt(2, f"Cannot start {argv[0]}: {error.strerror}") from error
    offset = 0
    try:
        while interruption.signum is None and child.poll() is None:
            if transcript is not None:
                offset = show_transcript(transcript, offset)
            time.sleep(0.05)
    except OSError:
        stop_child(child, signal.SIGTERM, runner)
        raise
    if interruption.signum is not None:
        # Let serial_capture flush buffered lines in finally. Default TERM bypasses it.
        stop_child(child, signal.SIGINT if capture else interruption.signum, runner)
    journal.append(step, "child_done", returncode=child.returncode)
    interruption.check()
    if signal_group(child.pid, 0):
        stop_child(child, signal.SIGTERM, runner)
        raise Halt(3, "Child left processes running. Check the port before reuse.")
    if transcript is not None:
        show_transcript(transcript, offset)
    return child.returncode


def hash_stream(data):
    sha = hashlib.sha256()
    for chunk in iter(lambda: data.read(65536), b""):
        sha.update(chunk)
    return sha.hexdigest()
