"""Analyze the observable serial sequence of one U2 or U3 bench run."""

import argparse
import re
import sys
from datetime import datetime
from itertools import zip_longest

TIMESTAMP = re.compile(r"(?:\[(?P<day>[0-9]{4}-[0-9]{2}-[0-9]{2}) )?"
                       r"([0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.([0-9]{1,6}))?"
                       r"(?(day)\])\s+(?:->\s+)?(.+)")
ROM_RESET = re.compile(r"^rst:0x([0-9a-f]+)\b", re.IGNORECASE)
LOCK_SKIP = "[lock] ドアが開いているため施錠しません"
MESSAGES = {
    "[sleep] deep sleep へ移行します": "sleep",
    LOCK_SKIP: "lock skip",
    "[light] 照明スイッチを押しました：上側": "light upper",
    "[light] 照明スイッチを押しました：下側": "light lower",
}
U2 = ["boot", "sleep"] + ["timer", "lock skip", "sleep"] * 2
TAPS = ["light upper", "sleep", "light lower", "sleep"] * 2


def analyze(unit, lines):
    events = []
    boot_pending = stopped = False
    power_on_at = previous_timer = None
    ignored = 0
    for number, raw in enumerate(lines, 1):
        message, stamp = raw.strip(), None
        if match := TIMESTAMP.fullmatch(message):
            day, clock, fraction, message = match.groups()
            try:
                # Pad fractions for Python versions that require six digits.
                instant = datetime.fromisoformat(f"{day or '0001-01-01'} {clock}.{fraction or '':0<6}")
                stamp = bool(day), instant, bool(fraction)
            except ValueError:
                pass  # Keep the serial message if its host timestamp is invalid.
        if not message or message == "[notify] 通知は未設定のためスキップ（スタブ）":
            continue

        event = MESSAGES.get(message)
        if re.fullmatch(r"\[boot\] 電池 [0-9]+%", message):
            event = "boot"
        elif re.fullmatch(r"\[timer\] 電池 [0-9]+% / (十分|低下|要交換)", message):
            event = "timer"

        stop = None
        planned_boot = not events or (unit == "u3" and events in (TAPS, ["boot", "sleep", *TAPS]))
        if message.startswith("[lock]") and (unit == "u3" or message != LOCK_SKIP):
            stop = "unexpected lock message"
        elif event == "boot":
            if boot_pending:
                stop = "repeated boot without sleep"
            elif not planned_boot:
                stop = "unexpected boot (possible reset)"
            boot_pending = True
        elif match := ROM_RESET.match(message):
            reason = int(match[1], 16)
            if reason == 5:  # Normal wake from deep sleep on ESP32.
                continue
            if reason != 1 or not planned_boot or power_on_at == len(events):
                stop = "ESP32 reset"
            power_on_at = len(events)
        elif message.startswith(("Brownout detector was triggered", "Rebooting...")):
            stop = "ESP32 reset evidence"
        elif event is None:
            ignored += 1
        if stop:
            print(f"STOP at line {number} ({stop}) {message}")
            stopped = True
        if event is not None:
            events.append(event)
        if event == "sleep":
            boot_pending = False
        if event == "timer":
            if previous_timer is not None:
                previous_line, start = previous_timer
                elapsed = "unavailable (need comparable, nondecreasing host timestamps)"
                if start and stamp and start[0] == stamp[0] and start[1] <= stamp[1]:
                    elapsed = f"{(stamp[1] - start[1]).total_seconds():.3f} s"
                    if not (start[2] and stamp[2]):
                        elapsed += " (whole-second host timestamp; resolution about 1 s)"
                print(f"Timer interval (lines {previous_line}–{number}, host) {elapsed}")
            previous_timer = number, stamp

    print("Serial evidence only. Physical behavior requires observation.")
    print(f"Parser ignored {ignored} unknown or malformed lines.")
    if stopped:
        return 3
    expected = U2
    if unit == "u3":
        first_boot = ["boot", "sleep"] if events[:1] == ["boot"] else []
        expected = first_boot + TAPS + ["boot", "sleep", "light upper", "sleep"]
    for step, (actual, wanted) in enumerate(zip_longest(events, expected), 1):
        if actual != wanted:
            print(f"INCOMPLETE {unit.upper()} log sequence at step {step} "
                  f"(expected {wanted or 'end of capture'}, found {actual or 'end of capture'})")
            return 1
    print(f"COMPLETE {unit.upper()} log sequence")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("unit", choices=("u2", "u3"))
    parser.add_argument("log", nargs="?", default="-", help="UTF-8 log file or - for stdin (default)")
    args = parser.parse_args()
    try:
        if args.log == "-":
            sys.stdin.reconfigure(encoding="utf-8-sig", errors="replace", newline=None)
            return analyze(args.unit, sys.stdin)
        with open(args.log, encoding="utf-8-sig", errors="replace") as log:
            return analyze(args.unit, log)
    except OSError as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
