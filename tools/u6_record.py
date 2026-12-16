"""Validate a saved U6 bench record against the final-run observations."""

import argparse
from decimal import Decimal, DecimalException
import json
from pathlib import Path
import sys


def number(value):
    return isinstance(value, Decimal) and value.is_finite()


def whole(value):
    return number(value) and value == value.to_integral_value()


def pair(value, valid):
    return isinstance(value, list) and len(value) == 2 and all(map(valid, value))


def unique_object(pairs):
    record = {}
    for key, value in pairs:
        if key in record:
            raise ValueError(f"duplicate field {key}")
        record[key] = value
    return record


def validate(record):
    if not isinstance(record, dict):
        raise ValueError("expected a JSON object")
    issues, failures = [], []

    def read(key, valid):
        if key in record and valid(record[key]):
            return record[key]
        issues.append(f"{'INVALID' if key in record else 'MISSING'}: {key}")

    direction = read("direction_a", lambda value: value in ("upper", "lower"))
    sign = read("upper_press_sign", lambda value: whole(value) and value in (-1, 1))
    if direction is not None and sign is not None and sign != (1 if direction == "upper" else -1):
        issues.append("INVALID: upper_press_sign disagrees with direction_a")
    swing = read("swing_deg", lambda value: pair(value, lambda angle: number(angle) and angle > 0))
    clearance = read("clearance_mm", lambda value: pair(value, number))
    force = read("force_n", lambda value: pair(value, lambda force: number(force) and force >= 0))
    for values, label in ((clearance, "Rest clearance (mm)"), (force, "Tip force (N)")):
        if values is not None:
            print(f"{label}, upper/lower: {values[0]} / {values[1]}")
    if force is not None:
        print("Documented estimates (docs/LIGHT_SWITCH.md): legacy servo figure about 5.5 N (derivation unreconciled, not a verified normal force); "
              "wide rockers press with roughly 2-4 N (TBD).")
        for side, value in zip(("upper", "lower"), force):
            print(f"  {side}: measured {value} N = {value / Decimal('5.5'):.2f} x the 5.5 N servo estimate, "
                  f"{value / 4:.2f}-{value / 2:.2f} x the 2-4 N rocker estimate")
        print("Descriptive only: estimates are unverified, scale reading taken as true, no uncertainty "
              "added; this changes no criterion, and synthetic data never establishes a physical result.")
    if clearance is not None and min(clearance) <= 0:
        failures.append("FAIL: rest clearance must be positive on both sides")

    def count(key, limit=None):
        return read(key, lambda value: whole(value) and value >= 0 and (limit is None or value <= limit))

    trials = count("trials")
    toggles = count("toggles_ok", trials)
    doubles = count("double_toggles", trials)
    if trials is not None and trials != 20:
        issues.append(f"INCOMPLETE: trials must describe exactly 20 consecutive cycles (recorded {trials})")
    if (trials is not None and trials <= 20 and toggles is not None and doubles is not None
            and doubles > trials - toggles):
        issues.append("INVALID: double_toggles overlaps toggles_ok")
    else:
        if trials is not None and toggles is not None and toggles < trials:
            failures.append(f"FAIL: {toggles}/{trials} single-toggle trials")
        if doubles:
            failures.append(f"FAIL: {doubles} double toggle cycle(s)")
    if read("manual_ok", lambda value: isinstance(value, bool)) is False:
        failures.append("FAIL: manual operation obstructed at rest")
    if read("pad_drag", lambda value: isinstance(value, bool)) is True:
        failures.append("FAIL: pad drag at rest")

    supply = read("supply", lambda value: value in ("USB", "separate 5 V"))
    reset = read("reset_seen", lambda value: isinstance(value, bool))
    captured = read("boot_log_captured", lambda value: isinstance(value, bool))
    if captured is False:
        issues.append("INCOMPLETE: boot_log_captured during a press is required")
    if captured or reset or "boot_log" in record:
        read("boot_log", lambda value: isinstance(value, str) and bool(value.strip()))
    if reset:
        failures.append(f"STOP: reset or brown-out recorded (supply {supply or 'unavailable'})")

    if issues or failures:
        print(*failures, *issues, sep="\n")
        return 2 if issues else 3
    print("PASS: recorded U6 bench criteria")
    # Firmware takes a single integer in its documented tuning range.
    upper, lower = swing
    if upper == lower and whole(upper) and 11 <= upper <= 15:
        print(f"LIGHT_PRESS_DELTA_DEG = {int(upper)}")
        print(f"LIGHT_UPPER_PRESS_SIGN = {int(sign):+d}")
    else:
        print("No firmware proposal: both swings must share a whole-degree value in 11–15 deg")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", help="UTF-8 JSON record file or - for stdin")
    args = parser.parse_args()
    try:
        data = sys.stdin.buffer.read() if args.record == "-" else Path(args.record).read_bytes()
        return validate(json.loads(data.decode("utf-8"), parse_int=Decimal, parse_float=Decimal,
                                   object_pairs_hook=unique_object))
    except (OSError, ValueError, DecimalException, RecursionError) as error:
        parser.exit(2, f"INVALID: {error}\n")


if __name__ == "__main__":
    sys.exit(main())
