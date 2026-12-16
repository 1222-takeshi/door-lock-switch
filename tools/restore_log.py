"""Analyze a saved serial log taken after `tools/bench.sh flash-main`.

  python3 tools/restore_log.py restore.txt     (or - / no file for stdin)

Expected after the restore: at most one planned power-on banner, then
`[boot]`, then `[sleep]`, and nothing else. The message and reset rules are the
ones in tools/bench_log.py. Exit 0 means that sequence, 1 incomplete, 2 invalid
arguments or unreadable log, 3 STOP.
"""

import argparse
import importlib.util
from pathlib import Path
import re
import sys

# Load by path: packet tools run Python with -I, which drops the script directory.
_spec = importlib.util.spec_from_file_location("bench_log", Path(__file__).resolve().with_name("bench_log.py"))
bench_log = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench_log)

EXPECTED = ["boot", "sleep"]
NOTE = ("Serial evidence only. The 60 s build prints the same boot and sleep lines, so this log "
        "cannot show which build is running: confirm that flash-main was run and finished.")


def analyze(lines):
    events = []
    power_on = False
    ignored = 0
    stopped = False
    for number, raw in enumerate(lines, 1):
        message = raw.strip()
        if match := bench_log.TIMESTAMP.fullmatch(message):
            message = match[4]
        if not message or message == "[notify] 通知は未設定のためスキップ（スタブ）":
            continue

        event = bench_log.MESSAGES.get(message)
        if re.fullmatch(r"\[boot\] 電池 [0-9]+%", message):
            event = "boot"
        elif re.fullmatch(r"\[timer\] 電池 [0-9]+% / (十分|低下|要交換)", message):
            event = "timer"

        stop = None
        if message.startswith("[lock]"):
            stop = "unexpected lock message"
        elif event == "timer":
            stop = "timer wake (60 s build may still be loaded)"
        elif event == "boot":
            if events == ["boot"]:
                stop = "repeated boot without sleep"
            elif events:
                stop = "unexpected boot (possible reset)"
        elif match := bench_log.ROM_RESET.match(message):
            reason = int(match[1], 16)
            if reason == 5:
                stop = "deep-sleep wake (nothing should wake the board)"
            elif reason != 1 or events or power_on:
                stop = "ESP32 reset"
            power_on = True
        elif message.startswith(("Brownout detector was triggered", "Rebooting...")):
            stop = "ESP32 reset evidence"
        elif event is None:
            ignored += 1
        if stop:
            print(f"STOP at line {number} ({stop}) {message}")
            stopped = True
        if event is not None:
            events.append(event)

    print(NOTE)
    print(f"Parser ignored {ignored} unknown or malformed lines.")
    if stopped:
        return 3
    if events != EXPECTED:
        step = next((i for i, (e, w) in enumerate(zip(events, EXPECTED)) if e != w), min(len(events), len(EXPECTED)))
        wanted = EXPECTED[step] if step < len(EXPECTED) else "end of capture"
        found = events[step] if step < len(events) else "end of capture"
        print(f"INCOMPLETE restore log sequence at step {step + 1} (expected {wanted}, found {found})")
        return 1
    print("COMPLETE restore log sequence")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", nargs="?", default="-", help="UTF-8 log file or - for stdin (default)")
    args = parser.parse_args()
    try:
        if args.log == "-":
            sys.stdin.reconfigure(encoding="utf-8-sig", errors="replace", newline=None)
            return analyze(sys.stdin)
        with open(args.log, encoding="utf-8-sig", errors="replace") as log:
            return analyze(log)
    except OSError as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
