"""Summarize a U4 deep-sleep current record from the bench quickstart."""

import argparse
from decimal import Decimal, DecimalException
import json
from pathlib import Path
import sys


STEADY_FAIL_ABOVE_MA = Decimal("1.0")


def field(record, name, valid, prefix=""):
    if name not in record:
        raise ValueError(f"MISSING {prefix}{name}")
    value = record[name]
    if not valid(value):
        raise ValueError(f"INVALID {prefix}{name}")
    return value


def nonnegative(value):
    return isinstance(value, Decimal) and value.is_finite() and value >= 0


def positive(value):
    return nonnegative(value) and value > 0


def text(value):
    return isinstance(value, str) and bool(value.strip())


def current_list(value, length):
    return isinstance(value, list) and len(value) == length and all(map(nonnegative, value))


def steady(record, config):
    row = field(record, config, lambda value: isinstance(value, dict))
    prefix = config + "."
    for name in ("wiring", "photo", "supply_path", "meter", "meter_range", "led", "ldo"):
        if name not in ("led", "ldo") or name in row:
            field(row, name, text, prefix)
    field(row, "supply_v", positive, prefix)
    reported = field(row, "steady_ma", lambda value: nonnegative(value) or
                     (current_list(value, 2) and value[0] <= value[1]), prefix)
    samples = field(row, "readings_ma", lambda value: current_list(value, 5), prefix)
    reported = reported if isinstance(reported, list) else [reported]
    readings = samples + reported
    low, high = min(readings), max(readings)
    band = "PASS"
    if high > STEADY_FAIL_ABOVE_MA:
        band = "FAIL"
    elif high > Decimal("0.2"):
        band = "CONDITIONAL"
    print(f"{config} {band} | steady {' to '.join(map(str, reported))} mA")
    print(f"  Five readings (mA) {', '.join(map(str, samples))}, mean {sum(samples) / len(samples):.4g}")
    print(f"  Recorded min/max {low} to {high} mA")
    return {"PASS": 0, "CONDITIONAL": 1, "FAIL": 3}[band], (low, high)


def timer_report(timer, last):
    if timer in ("skipped", "not measurable"):
        print(f"Timer {timer}")
        return
    if not isinstance(timer, dict):
        raise ValueError("INVALID timer")
    field(timer, "configuration", lambda value: value == last, "timer.")
    peak = field(timer, "peak_ma", positive, "timer.")
    duration = field(timer, "duration_s", positive, "timer.")
    field(timer, "flash_main_restored", lambda value: value is True, "timer.")
    print(f"{last} timer (descriptive, 60 s build) {peak} mA peak, {duration} s")


def sensitivity(record, bounds):
    event_drain = timer_part = light_part = wifi_part = Decimal(0)
    scenario = "standing drain only"
    if "usage" in record:
        usage = field(record, "usage", lambda value: isinstance(value, dict))
        light = field(usage, "light_presses_per_day", nonnegative, "usage.")
        wifi = field(usage, "notifications_per_day", nonnegative, "usage.")
        timer_wakes = 4
        timer_part, light_part, wifi_part = timer_wakes * Decimal("0.3"), light * Decimal("0.4"), wifi * Decimal("1.5")
        event_drain = timer_part + light_part + wifi_part
        scenario = (f"daily events at placeholder costs ({timer_wakes} timer wakes × 0.3 mAh, "
                    f"{light} light presses × 0.4 mAh, {wifi} Low/Replace notifications × 1.5 mAh)")
    print(f"Battery sensitivity (not measured lifetime), {scenario}")
    print("  2000 mAh alkaline AA x4 / 1900 mAh NiMH AA x5")
    print("  Assumptions: nominal capacity fully usable, no self-discharge, temperature or cutoff derating;")
    print("  the recorded steady value is held constant for 24 h; event costs are placeholders, not measured;")
    print("  days = capacity / (24 h x steady mA + event mAh/day). Descriptive arithmetic only.")
    for config, endpoints in bounds.items():
        for current in sorted(set(endpoints)):
            drain = 24 * current + event_drain
            days = " / ".join(f"{capacity / drain:.4g}" for capacity in (2000, 1900)) if drain else "unbounded"
            print(f"  {config} at {current} mA -> {drain:.4g} mAh/day -> {days} days")
            print(f"    = sleep {24 * current:.4g} + timer {timer_part:.4g} + light {light_part:.4g}"
                  f" + notifications {wifi_part:.4g} mAh/day")


def analyze(record):
    if not isinstance(record, dict):
        raise ValueError("INVALID record (expected an object)")
    result, bounds, errors = 0, {}, []
    last = "b" if record.get("c") == "not built" else "c"
    for config in "abc":
        if config == "c" and last == "b":
            print("c NOT BUILT")
            continue
        try:
            grade, bounds[config] = steady(record, config)
            result = max(result, grade)
        except ValueError as error:
            errors.append(str(error))
    if errors:
        raise ValueError("\n".join(errors))
    if "timer" in record:
        timer_report(record["timer"], last)
    sensitivity(record, bounds)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", help="UTF-8 JSON record file or - for stdin")
    args = parser.parse_args()
    try:
        data = sys.stdin.buffer.read() if args.record == "-" else Path(args.record).read_bytes()
        record = json.loads(data.decode("utf-8"), parse_int=Decimal, parse_float=Decimal, parse_constant=Decimal)
        return analyze(record)
    except (OSError, ValueError, DecimalException) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    sys.exit(main())
