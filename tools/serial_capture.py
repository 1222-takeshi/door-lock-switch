"""Save a timestamped serial capture for tools/bench_log.py (read-only, no upload).

Reads PORT for a bounded time and writes each line as '[YYYY-MM-DD HH:MM:SS.mmm] text' (host local time, the
format bench_log.py reads) to a NEW file. The port is never guessed, an
existing output file is never overwritten, and nothing is uploaded.

A serial device is read directly (standard library only): 115200 8N1 raw, after
the usual DTR/RTS auto-reset pulse so the board restarts and prints its boot
log. This replaces 'arduino-cli monitor', which exited at once with no output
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


def is_tty(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        return os.isatty(fd)
    finally:
        os.close(fd)


def open_serial(path):
    """Open a tty raw at 115200 8N1 without becoming its controlling terminal."""
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        attrs = termios.tcgetattr(fd)
        attrs[0] = 0  # iflag: no translation, no flow control
        attrs[1] = 0  # oflag
        attrs[2] = (attrs[2] & ~(termios.CSIZE | termios.PARENB | termios.CSTOPB | termios.CRTSCTS)
                    | termios.CS8 | termios.CREAD | termios.CLOCAL)
        attrs[3] = 0  # lflag: raw
        attrs[4] = attrs[5] = termios.B115200
        attrs[6][termios.VMIN], attrs[6][termios.VTIME] = 0, 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        return fd
    except BaseException:
        os.close(fd)
        raise


def modem(fd, set_bits=0, clear_bits=0):
    for request, bits in ((termios.TIOCMBIC, clear_bits), (termios.TIOCMBIS, set_bits)):
        if bits:
            fcntl.ioctl(fd, request, bits.to_bytes(4, "little"))


def reset_pulse(fd):
    """Standard ESP32 auto-reset: EN low via RTS (DTR released), then run."""
    try:
        modem(fd, set_bits=termios.TIOCM_RTS, clear_bits=termios.TIOCM_DTR)
        time.sleep(0.1)
        modem(fd, clear_bits=termios.TIOCM_RTS | termios.TIOCM_DTR)
    except OSError:
        pass  # pty or adapter without modem lines: just read


def read_serial(path, seconds, out):
    """Write timestamped lines for 'seconds'; returns (line count, error or None)."""
    count, pending, error = 0, b"", None
    fd = open_serial(path)
    try:
        reset_pulse(fd)
        deadline = time.monotonic() + seconds
        while (remaining := deadline - time.monotonic()) > 0:
            if not select.select([fd], [], [], remaining)[0]:
                break
            try:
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
    finally:
        os.close(fd)
    return count, error


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="existing serial port, named explicitly (see 'tools/bench.sh ports')")
    parser.add_argument("--out", required=True, help="new output file (refused if it already exists)")
    parser.add_argument("--seconds", required=True, type=duration, help=f"capture length, above 0 and at most {MAX_SECONDS}")
    args = parser.parse_args(argv)
    if args.port.startswith("-"):
        parser.error(f"port must not start with '-' (looks like an option): {args.port}")
    if not os.path.exists(args.port):
        parser.error(f"port not found: {args.port} (list: tools/bench.sh ports)")
    direct = is_tty(args.port)
    cli = None if direct else find_cli()
    if cli is None and not direct:
        parser.error("arduino-cli not found; this tool installs nothing (see firmware/README.md)")
    try:
        out = open(args.out, "x", encoding="utf-8", newline="\n")  # 'x': never overwrite
    except OSError as error:
        parser.error(f"cannot create {args.out}: {error}")

    if direct:
        with out:
            try:
                count, error = read_serial(args.port, args.seconds, out)
            except OSError as exc:
                print(f"serial_capture: cannot read {args.port}: {exc}", file=sys.stderr)
                return 1
        if error:
            print(f"serial_capture: port failed ({error}) after {count} line(s); "
                  f"partial capture kept: {args.out}", file=sys.stderr)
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
