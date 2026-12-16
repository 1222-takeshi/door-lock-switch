"""Save a timestamped serial capture for tools/bench_log.py (read-only, no upload).

Runs 'arduino-cli monitor -p PORT -c baudrate=115200' for a bounded time and
writes each line as '[YYYY-MM-DD HH:MM:SS.mmm] text' (host local time, the
format bench_log.py reads) to a NEW file. The port is never guessed, an
existing output file is never overwritten, and nothing is uploaded."""

import argparse
import math
import os
import queue
import shutil
import subprocess
import sys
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
    cli = find_cli()
    if cli is None:
        parser.error("arduino-cli not found; this tool installs nothing (see firmware/README.md)")
    try:
        out = open(args.out, "x", encoding="utf-8", newline="\n")  # 'x': never overwrite
    except OSError as error:
        parser.error(f"cannot create {args.out}: {error}")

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
