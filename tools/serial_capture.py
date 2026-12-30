"""Save a timestamped serial capture for tools/bench_log.py (read-only, no upload).

Reads PORT for a bounded time and writes each line as '[YYYY-MM-DD HH:MM:SS.mmm] text' (host local time, the
format bench_log.py reads) to a NEW file. The port is never guessed, an
existing output file is never overwritten, and nothing is uploaded.

A serial device is read directly (standard library only) at 115200 8N1 raw.
Use --reset to pulse ESP32 EN via RTS and capture a fresh boot log.
This replaces 'arduino-cli monitor', which exited at once with no output
in the 2026-12-30 Stage A session. A port that is not a terminal device (a plain
file, as in the stub tests) still goes through 'arduino-cli monitor -p PORT -c
baudrate=115200'."""

import argparse
import fcntl
import math
import os
import queue
import select
import shutil
import stat
import struct
import subprocess
import sys
import termios
import threading
import time
from datetime import datetime

MAX_SECONDS = 3600


def find_cli():
    home = os.path.expanduser("~/.local/bin/arduino-cli")  # same lookup as tools/bench.sh
    return shutil.which("arduino-cli") or (home if os.access(home, os.X_OK) else None)


def duration(text):
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not 0 < value <= MAX_SECONDS:
        raise argparse.ArgumentTypeError(f"must be a number above 0 and at most {MAX_SECONDS} seconds: {text!r}")
    return value


def stamp(moment):
    return moment.strftime("[%Y-%m-%d %H:%M:%S.") + f"{moment.microsecond // 1000:03d}]"


def pump(stream, lines):
    for raw in iter(stream.readline, b""):
        lines.put((datetime.now(), raw.decode("utf-8", errors="replace").rstrip("\r\n")))
    lines.put(None)


def configure_serial(fd):
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0  # iflag: no translation, no flow control
    attrs[1] = 0  # oflag
    attrs[2] &= ~(termios.CSIZE | termios.PARENB | termios.CSTOPB | termios.CRTSCTS | termios.HUPCL)
    attrs[2] |= termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[3] = 0  # lflag: raw
    attrs[4] = attrs[5] = termios.B115200
    attrs[6][termios.VMIN], attrs[6][termios.VTIME] = 0, 0
    termios.tcsetattr(fd, termios.TCSANOW, attrs)


def prepare_modem_lines(fd, reset):
    released = struct.pack("i", termios.TIOCM_RTS | termios.TIOCM_DTR)
    if reset:
        # Set RTS and release DTR together so GPIO0 is high when EN is released.
        fcntl.ioctl(fd, termios.TIOCMSET, struct.pack("i", termios.TIOCM_RTS))
        try:
            time.sleep(0.1)
        finally:
            fcntl.ioctl(fd, termios.TIOCMBIC, released)
    else:
        fcntl.ioctl(fd, termios.TIOCMBIC, released)


def read_serial(fd, seconds, out, reset):
    """Write timestamped lines for 'seconds'; returns (line count, error or None)."""
    count, pending, error = 0, b"", None
    configure_serial(fd)
    try:
        prepare_modem_lines(fd, reset)
    except OSError as exc:
        if reset:
            print(f"serial_capture: auto-reset failed ({exc}); press EN/reset once now to capture boot",
                  file=sys.stderr, flush=True)
    deadline = time.monotonic() + seconds
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            if not select.select([fd], [], [], remaining)[0]:
                break
            chunk = os.read(fd, 4096)
        except BlockingIOError:
            continue
        except OSError as exc:  # e.g. adapter unplugged
            error = exc
            break
        if not chunk:
            error = OSError("port closed")
            break
        moment, pending = datetime.now(), pending + chunk
        *done, pending = pending.split(b"\n")
        for raw in done:
            out.write(f"{stamp(moment)} {raw.decode('utf-8', errors='replace').rstrip(chr(13))}\n")
            count += 1
    if pending:  # final partial line
        out.write(f"{stamp(datetime.now())} {pending.decode('utf-8', errors='replace').rstrip(chr(13))}\n")
        count += 1
    return count, error


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="existing serial port, named explicitly (see 'tools/bench.sh ports')")
    parser.add_argument("--out", required=True, help="new output file (refused if it already exists)")
    parser.add_argument("--seconds", required=True, type=duration, help=f"capture length, above 0 and at most {MAX_SECONDS}")
    parser.add_argument("--reset", action="store_true", help="pulse ESP32 EN on a direct serial port to capture boot")
    args = parser.parse_args(argv)
    if args.port.startswith("-"):
        parser.error(f"port must not start with '-' (looks like an option): {args.port}")
    try:
        port_mode = os.stat(args.port).st_mode
    except OSError:
        parser.error(f"port not found: {args.port} (list: tools/bench.sh ports)")
    if os.path.lexists(args.out):
        parser.error(f"cannot create {args.out}: file already exists")
    fd = None
    if stat.S_ISCHR(port_mode):
        try:
            fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError as exc:
            print(f"serial_capture: cannot open {args.port}: {exc}", file=sys.stderr)
            return 1
        if not os.isatty(fd):
            os.close(fd)
            fd = None
    cli = None if fd is not None else find_cli()
    if cli is None and fd is None:
        parser.error("arduino-cli not found; this tool installs nothing (see firmware/README.md)")
    try:
        out = open(args.out, "x", encoding="utf-8", newline="\n")  # 'x': never overwrite
    except OSError as error:
        if fd is not None:
            os.close(fd)
        parser.error(f"cannot create {args.out}: {error}")

    if fd is not None:
        try:
            with out:
                count, error = read_serial(fd, args.seconds, out, args.reset)
        except (OSError, termios.error) as exc:
            print(f"serial_capture: cannot read {args.port}: {exc}", file=sys.stderr)
            return 1
        finally:
            os.close(fd)
        if error:
            print(f"serial_capture: port failed ({error}) after {count} line(s); "
                  f"partial capture kept: {args.out}", file=sys.stderr)
            return 1
        if not count:
            print(f"serial_capture: no serial data in {args.seconds:g} s; empty capture kept: {args.out}",
                  file=sys.stderr)
            return 1
        print(f"serial_capture: {count} line(s) in {args.seconds:g} s saved to {args.out}")
        return 0

    count = 0
    with out:
        monitor = subprocess.Popen([cli, "monitor", "-p", args.port, "-c", "baudrate=115200"],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        lines = queue.Queue()
        reader = threading.Thread(target=pump, args=(monitor.stdout, lines), daemon=True)
        deadline, eof = time.monotonic() + args.seconds, False
        reader.start()
        try:
            while (remaining := deadline - time.monotonic()) > 0:
                try:
                    item = lines.get(timeout=remaining)
                except queue.Empty:
                    break
                if item is None:
                    eof = True
                    break
                out.write(f"{stamp(item[0])} {item[1]}\n")
                count += 1
        finally:
            # EOF can precede process exit, or a helper can keep the pipe open.
            exited = monitor.poll() is not None
            if not exited:
                monitor.terminate()
                try:
                    monitor.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    monitor.kill()
                    monitor.wait()
            reader.join(timeout=2)
            while not eof:  # lines (and a final partial line) buffered at stop
                try:
                    item = lines.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    break
                out.write(f"{stamp(item[0])} {item[1]}\n")
                count += 1
    if eof or exited:
        print(f"serial_capture: monitor ended early (exit {monitor.returncode}) after {count} line(s); "
              f"partial capture kept: {args.out}", file=sys.stderr)
        return 1
    print(f"serial_capture: {count} line(s) in {args.seconds:g} s saved to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
