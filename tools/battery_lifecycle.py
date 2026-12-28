"""Read-only: replay daily-use scenarios through the firmware battery estimator constants.

  python3 tools/battery_lifecycle.py [--profile {all,alkaline,nimh}] [--sleep-ma MA]
                                     [--divider-drain] [--divider-drain-ma MA]
                                     [--divider-top-ohm OHM --divider-bottom-ohm OHM]
                                     [--divider-ratio-error-pct PCT] ...
                                     [--load-collapse-threshold-v V] ...
                                     [--timer-wake-duration-s S] ...
                                     [--alkaline-self-discharge-pct-per-month PCT]
                                     [--nimh-self-discharge-pct-per-month PCT]
                                     [--storage-months MONTHS] ...
                                     [--start-charge-pct PCT] ...
                                     [--derating-{alkaline,nimh}-pct-at-{0c,40c} PCT]
                                     [--combined-spread] [--usage-patterns] [--profile-compare]
                                     [--compare-sleep-ma MA] ... [--compare-temperature TEMP] ...
                                     [--compare-usage-pattern PATTERN] ...
                                     [--compare-start-charge-pct PCT] ...
                                     [--compare-divider-drain] [--compare-divider-drain-ma MA] ...
                                     [--compare-notification-cadence ATTEMPTS] ...
                                     [--compare-held-button-drain CYCLES] ...
                                     [--compare-storage-months MONTHS] ...
                                     [--compare-timer-wake-duration-s S] ...
                                     [--compare-load-collapse-threshold-v V] ...
                                     [--compare-divider-top-ohm OHM --compare-divider-bottom-ohm OHM] ...
                                     [--weekly-rhythm] [--held-button-drain] [--notification-cadence]
                                     [--year-profile] [--year-rhythm RHYTHM]
                                     [--winter-month MONTH] ... [--summer-month MONTH] ...
                                     [--away-month MONTH] ... [--away-days DAYS] ...
                                     [--light-presses N] [--timer-wakes N]
                                     [--notifications N] [--lock-cycles N]
                                     [--root DIR]

Reads the pack profiles, discharge curves, event-cost placeholders, timer interval,
and level thresholds directly from firmware/battery_estimator.h and
firmware/door_lock.ino (also summarized in docs/POWER_BUDGET.md), then mirrors the
estimator logic from firmware/battery_estimator.h. Optional self-discharge
assumptions add a constant daily loss of nominal capacity over a 30-day month.
Optional temperature derating assumptions compare reduced usable capacity at
0 °C and 40 °C against the 20–25 °C nominal profile.

Repeat --storage-months to compare estimated starting percentages for both
profiles after storage. Each 30-day month uses the configured self-discharge
rates and the resistor-based divider standing drain (or --divider-drain-ma).
The storage estimate starts from full nominal capacity and uses only these
two drains. A zero-only request produces the usual report.

Repeat --start-charge-pct to compare moderate-use Low/Replace timing for both
profiles starting from stated installation percentages (0–100) instead of 100%,
using the existing model and the report's sleep, divider and self-discharge
inputs at nominal capacity. A 100%-only request reproduces existing outputs
exactly.

Repeat --away-month (1–12) with --year-profile to apply the holiday away
pattern (timer wakes only: no light presses, no notifications, no lock cycles;
standing sleep, divider, self-discharge and any seasonal derating continue) to
the stated month(s), while the other months follow the year-profile rhythm and
season composition. Omitting --away-month reproduces the existing year profile
output exactly.

Repeat --away-days to compare holiday away-days per 360-day model year (0–360)
against 0 away-days next to the year profile for both profiles. Away days
consume timer wakes only (no light presses, no notifications, no lock cycles;
standing sleep, divider and self-discharge continue), spread evenly across the
year. A zero-only request reproduces existing outputs exactly.

Each scenario also shows sensitivity to four constant sleep-current analysis
inputs spanning U4's documented bands, with the same event rates. Next to that
table it reports the battery divider standing drain as a labelled analysis
estimate computed from the documented nominal divider values (120 kOhm / 100
kOhm, ratio 2.20, 6 V nominal pack -> about 27 uA) and splits a sleep input into
divider share versus board share. By default (or with a zero component),
--sleep-ma is the total sleep input. With a separate divider component,
--sleep-ma is the board-only input and the model adds the divider current.
--divider-drain uses the resistor-based estimate; --divider-drain-ma overrides it.

To model a U5 resistor pair, supply both --divider-top-ohm and
--divider-bottom-ohm in ohms. For example, use --divider-top-ohm 110000
--divider-bottom-ohm 90000 for an illustrative pair. The report computes the
standing current at 6 V and the effective ratio and its error versus 2.20
from the same pair. Add --divider-drain when --sleep-ma is board-only.
Nonzero derived errors also appear in the divider-ratio sensitivity table.

Repeat --divider-ratio-error-pct to compare assumed actual divider ratios
against the 2.20 design ratio. The optional report uses U5 pack-voltage points
and a resting-voltage model derived from each profile's discharge curve.

Repeat --load-collapse-threshold-v to compare assumed thresholds in V per cell
against the firmware default. The optional report uses an illustrative load
voltage drop and shows both profiles.

Repeat --timer-wake-duration-s to compare assumed active timer wake durations
in seconds against the placeholder timer event cost. Rather than inventing a
new wake current, the analysis treats the parsed placeholder timer event cost
as corresponding to a labelled 10 s baseline duration and scales wake charge
linearly with duration, comparing timer wake daily drain against deep-sleep
standing drain.

--combined-spread compares the main report's nominal result with the U4 grid
endpoints and the self-discharge and seasonal examples in docs/POWER_BUDGET.md.

--usage-patterns compares the built-in idle, light, moderate and heavy use
patterns (0, 2, 4 and 10 light presses per day). It uses the firmware timer
rate, zero notifications and lock cycles, and the report's selected profiles,
sleep, divider and self-discharge inputs at nominal capacity.

--profile-compare appends both profiles' Low and Replace estimates for each
report scenario at the existing nominal, winter and summer temperatures,
followed by a light-press crossover summary (0–100 presses/day, step 1)
reporting where each profile has the longer days-to-Replace and any crossover
press count in range. It uses the same sleep and divider inputs and each
profile's configured self-discharge and temperature derating assumptions.
Repeat --compare-sleep-ma with --profile-compare to also compare both profiles
at stated non-default sleep currents, reusing the sleep-current sensitivity
input framing (board sleep plus divider when a separate divider component is
enabled). Omitting --compare-sleep-ma (or stating only the report's sleep
current) reproduces the default comparison output exactly.
Repeat --compare-temperature (nominal, winter, summer) with --profile-compare
to compare both profiles at the stated temperature regime(s), reusing the
configured temperature derating inputs, standalone or alongside
--compare-sleep-ma. Omitting --compare-temperature (or selecting all three)
reproduces the default comparison output exactly.
Repeat --compare-usage-pattern (idle, light, moderate, heavy) with
--profile-compare to compare both profiles under the stated built-in usage
pattern(s) from --usage-patterns (0, 2, 4 or 10 light presses/day, firmware
timer rate, zero notifications and zero lock cycles), standalone or alongside
--compare-sleep-ma and --compare-temperature. Omitting --compare-usage-pattern
reproduces the default comparison output exactly.
Repeat --compare-start-charge-pct (0–100) with --profile-compare to also
compare both profiles from stated starting installation charge percentage(s),
reusing the starting-charge model from --start-charge-pct (offsetting initial
counted consumption at installation), standalone or alongside --compare-sleep-ma,
--compare-temperature and --compare-usage-pattern. Omitting
--compare-start-charge-pct (or stating only 100) reproduces the default
comparison output exactly.
Pass --compare-divider-drain (to add the resistor-based divider standing drain
estimate) and/or repeat --compare-divider-drain-ma (>= 0 mA) with
--profile-compare to also compare both profiles across stated divider standing
drain component(s), reusing the separate divider drain framing (nonzero divider
drain added to board-only sleep; 0 mA excludes a separate divider component),
standalone or alongside --compare-sleep-ma, --compare-temperature,
--compare-usage-pattern and --compare-start-charge-pct. Omitting both (or
stating only the report's divider drain) reproduces the default comparison
output exactly.
Repeat --compare-notification-cadence (assumed notification attempts/day once
Low/Replace, >= 0, e.g. 0, 1, 4 or 24 from --notification-cadence) with
--profile-compare to also compare both profiles across stated notification
cadence(s), reusing the placeholder notification cost starting on the day the
estimator reaches Low, standalone or alongside --compare-sleep-ma,
--compare-temperature, --compare-usage-pattern, --compare-start-charge-pct and
--compare-divider-drain/--compare-divider-drain-ma. Omitting
--compare-notification-cadence (or stating only a cadence matching every
compared scenario's notification rate) reproduces the default comparison output
exactly.
Repeat --compare-held-button-drain (assumed extra light-press wake cycles/day
from limitation #117, >= 0, e.g. 0, 10 or 60 from --held-button-drain) with
--profile-compare to also compare both profiles across stated held-button
drain(s), adding each extra wake cycle at the placeholder light-press cost on
top of each baseline scenario's light presses/day, standalone or alongside
--compare-sleep-ma, --compare-temperature, --compare-usage-pattern,
--compare-start-charge-pct, --compare-divider-drain/--compare-divider-drain-ma
and --compare-notification-cadence. Omitting --compare-held-button-drain (or
stating only 0) reproduces the default comparison output exactly.
Repeat --compare-storage-months (storage duration in 30-day months, >= 0, e.g.
0, 3, 6 or 12 from --storage-months) with --profile-compare to also compare
both profiles after stated storage period(s), reusing the storage-period model
(each profile's configured self-discharge and the resistor-based divider
standing drain, or --divider-drain-ma including 0), standalone or alongside
--compare-sleep-ma, --compare-temperature, --compare-usage-pattern,
--compare-start-charge-pct, --compare-divider-drain/--compare-divider-drain-ma,
--compare-notification-cadence and --compare-held-button-drain. Omitting
--compare-storage-months (or stating only 0) reproduces the default comparison
output exactly.
Repeat --compare-timer-wake-duration-s (assumed active timer wake duration in
seconds, 0–86400, e.g. 1, 5, 10 or 20 from --timer-wake-duration-s) with
--profile-compare to also compare both profiles at stated timer wake
duration(s), reusing the timer wake duration assumption (treating the parsed
placeholder timer wake cost as a 10 s baseline and scaling wake charge linearly
with duration while keeping standing deep-sleep drain on the 24 h basis),
standalone or alongside --compare-sleep-ma, --compare-temperature,
--compare-usage-pattern, --compare-start-charge-pct,
--compare-divider-drain/--compare-divider-drain-ma,
--compare-notification-cadence, --compare-held-button-drain and
--compare-storage-months. Omitting --compare-timer-wake-duration-s (or stating
only 10) reproduces the default comparison output exactly.
Repeat --compare-load-collapse-threshold-v (assumed threshold in V per cell,
>= 0, e.g. the values from --load-collapse-threshold-v) with --profile-compare
to also compare both profiles at stated load-collapse threshold(s), reusing the
load-collapse threshold assumption (a daily load check using the profile curve
and the illustrative load voltage drop; the assumed check adds zero daily
drain). The default count-only comparison stays as the "none" baseline row.
Works standalone or alongside every other --compare-* option. Omitting
--compare-load-collapse-threshold-v reproduces the default comparison output
exactly.
Repeat --compare-divider-top-ohm with --compare-divider-bottom-ohm (ohms, > 0,
paired in order) with --profile-compare to also compare both profiles at stated
divider resistor pairs, reusing the measured-resistor model from
--divider-top-ohm/--divider-bottom-ohm (the pair's ratio error against the
2.20 design ratio; a separate divider drain component becomes the pair's
resistor-based estimate). The default row stays as the "report" baseline, and
stating only the nominal 120000/100000 pair reproduces the default comparison
output exactly. Works standalone or alongside every other --compare-* option.

--weekly-rhythm compares weekday and weekend press rates for both profiles at
nominal capacity, and appends a temperature sensitivity table for both profiles
when any temperature derating input is nonzero. It uses the same timer, sleep,
divider and self-discharge assumptions as --usage-patterns, and reuses the
existing per-profile temperature derating model. Weeks start on Monday, and
estimates count through the first day that crosses each threshold, including
partial weeks.

--held-button-drain estimates the effect of documented limitation #117 for both
profiles. It adds 0, 10 or 60 extra light-press wake cycles per day to the
moderate-use pattern, using the parsed placeholder light-press cost and the
same timer, sleep, divider and self-discharge assumptions as --weekly-rhythm.

--notification-cadence compares 0, 1, 4 and 24 notification attempts per day
once Low/Replace, using the parsed placeholder notification cost. It uses the
moderate-use pattern and the same profile assumptions as --weekly-rhythm.

All reported day counts are estimates based on placeholder event costs, not
measured battery lifetime. Notifications apply only once the estimator level
reaches Low or Replace (mirroring door_lock.ino notifyBatteryIfNeeded()).
Descriptive only: no pass/fail verdict or acceptance criterion is implied.
Nothing is edited. Exit 0 on success, 2 on invalid option or unreadable firmware.
"""

import argparse
from dataclasses import dataclass, replace
from decimal import Decimal, DecimalException
from enum import Enum
from itertools import product
from math import isfinite
from pathlib import Path
import re
import struct
import sys

ESTIMATOR_HEADER = "firmware/battery_estimator.h"
FIRMWARE_SKETCH = "firmware/door_lock.ino"
# Analysis inputs spanning the U4 bands in docs/BENCH_QUICKSTART.md.
SLEEP_SENSITIVITY_MA = (Decimal("0.1"), Decimal("0.2"), Decimal("0.5"), Decimal("1.0"))
# Nominal divider design values from firmware/door_lock.ino comments,
# firmware/README.md and docs/POWER_BUDGET.md: R_TOP 120 kOhm, R_BOT 100 kOhm
# (220 kOhm total, ratio 2.20), 6 V nominal pack -> about 27 uA.
DIVIDER_TOP_OHM = Decimal(120000)
DIVIDER_BOTTOM_OHM = Decimal(100000)
DIVIDER_DESIGN_RESISTORS = (DIVIDER_TOP_OHM, DIVIDER_BOTTOM_OHM)
DIVIDER_DESIGN_RATIO = (DIVIDER_TOP_OHM + DIVIDER_BOTTOM_OHM) / DIVIDER_BOTTOM_OHM
DIVIDER_NOMINAL_PACK_V = Decimal("6.0")
# Supply points from the U5 procedure in docs/BENCH_QUICKSTART.md.
U5_PACK_VOLTS = tuple(map(Decimal, ("4.0", "4.5", "5.0", "5.5", "6.0", "6.6")))
# Illustrative voltage drop used only by the load-collapse sensitivity analysis.
ASSUMED_LOAD_DROP_CELL_V = Decimal("0.15")
# Assumed baseline active duration (seconds) represented by MAH_PER_TIMER_WAKE
# for the timer wake duration analysis (analysis assumption, not a measurement).
ASSUMED_TIMER_WAKE_DURATION_S = Decimal("10")
MAX_TIMER_WAKE_DURATION_S = Decimal(86400)
SELF_DISCHARGE_MONTH_DAYS = Decimal(30)
YEAR_PROFILE_MONTHS = 12
YEAR_PROFILE_DAYS = Decimal(YEAR_PROFILE_MONTHS) * SELF_DISCHARGE_MONTH_DAYS
MAX_SELF_DISCHARGE_PCT = Decimal(100)
DERATING_TEMPERATURES_C = (0, 40)
# Example assumptions from docs/POWER_BUDGET.md, used only in the combined view.
EXAMPLE_SELF_DISCHARGE_PCT_PER_MONTH = {"alkaline": Decimal("0.25"), "nimh": Decimal("1.25")}
EXAMPLE_TEMPERATURE_DERATING_PCT = {
    "alkaline": (Decimal(20), Decimal(5)),
    "nimh": (Decimal(10), Decimal(3)),
}
MAX_CLI_VALUE = Decimal("1000000000")
DAY_LOOP_THRESHOLD = 50000
CROSSOVER_LIGHT_PRESS_RANGE = range(0, 101)


class Level(Enum):
    OK = "OK"
    LOW = "Low"
    REPLACE = "Replace"


@dataclass(frozen=True)
class CurvePoint:
    cell_volts: Decimal
    percent: Decimal


@dataclass(frozen=True)
class Profile:
    key: str
    label: str
    curve: tuple
    cells: int
    capacity_mah: Decimal
    self_discharge_pct_per_month: Decimal = Decimal(0)


@dataclass(frozen=True)
class EstimatorConstants:
    alkaline: Profile
    nimh: Profile
    mah_per_light_push: Decimal
    mah_per_timer_wake: Decimal
    mah_per_notify: Decimal
    mah_per_lock_cycle: Decimal
    level_ok_min: Decimal
    level_low_min: Decimal
    load_cell_min_v: Decimal
    default_timer_wakes_per_day: Decimal


@dataclass(frozen=True)
class Scenario:
    name: str
    light_presses_per_day: Decimal
    timer_wakes_per_day: Decimal
    notifications_per_day: Decimal
    lock_cycles_per_day: Decimal = Decimal(0)
    sleep_ma: Decimal = Decimal(0)
    divider_drain_ma: Decimal = Decimal(0)


@dataclass(frozen=True)
class SimulationResult:
    scenario: Scenario
    profile: Profile
    ok_daily_mah: Decimal
    low_daily_mah: Decimal
    days_to_low: object
    days_to_replace: object
    percent_at_low: object
    percent_at_replace: object
    consumed_at_low: object
    consumed_at_replace: object


def _strip_line_comments(text):
    return re.sub(r"//[^\n]*", "", text)


def _parse_float_literal(raw, name, source):
    cleaned = re.sub(r"[fFlL]+$", "", raw.strip())
    try:
        value = Decimal(cleaned)
    except DecimalException as exc:
        raise ValueError(f"cannot parse {name} ({raw!r}) from {source}") from exc
    if not value.is_finite():
        raise ValueError(f"nonfinite {name} ({raw!r}) in {source}")
    return value


def _parse_uint_product(expr, name, source):
    value = Decimal(1)
    for part in expr.split("*"):
        cleaned = re.sub(r"[uUlL]+$", "", part.strip())
        if not re.fullmatch(r"\d+", cleaned):
            raise ValueError(f"cannot parse {name} ({expr!r}) from {source}")
        value *= Decimal(cleaned)
    return value


def _parse_curve(text, func_name):
    pattern = rf"inline\s+const\s+CurvePoint\*\s+{func_name}\s*\([^)]*\)\s*\{{(.*?)\n\}}"
    matches = re.findall(pattern, text, re.S)
    if len(matches) != 1:
        raise ValueError(f"cannot read {func_name} from {ESTIMATOR_HEADER}")
    pairs = re.findall(r"\{\s*([+-]?\d+(?:\.\d+)?f?)\s*,\s*([+-]?\d+(?:\.\d+)?f?)\s*\}", matches[0])
    if not pairs:
        raise ValueError(f"empty curve in {func_name} ({ESTIMATOR_HEADER})")
    return tuple(
        CurvePoint(
            cell_volts=_parse_float_literal(v, f"{func_name}.cellVolts", ESTIMATOR_HEADER),
            percent=_parse_float_literal(p, f"{func_name}.percent", ESTIMATOR_HEADER),
        )
        for v, p in pairs
    )


def _parse_profile(text, func_name, curve_func, key, label):
    curve = _parse_curve(text, curve_func)
    pattern = rf"inline\s+Profile\s+{func_name}\s*\(\s*\)\s*\{{(.*?)\n\}}"
    matches = re.findall(pattern, text, re.S)
    if len(matches) != 1:
        raise ValueError(f"cannot read {func_name} from {ESTIMATOR_HEADER}")
    ret = re.findall(r"return\s+Profile\s*\(\s*curve\s*,\s*n\s*,\s*(\d+)\s*,\s*([+-]?\d+(?:\.\d+)?f?)\s*\)\s*;", matches[0])
    if len(ret) != 1:
        raise ValueError(f"cannot read Profile arguments in {func_name} ({ESTIMATOR_HEADER})")
    cells = int(ret[0][0])
    capacity = _parse_float_literal(ret[0][1], f"{func_name}.capacityMah", ESTIMATOR_HEADER)
    return Profile(key=key, label=label, curve=curve, cells=cells, capacity_mah=capacity)


def _parse_header_level_defaults(text):
    pattern = (
        r"inline\s+Level\s+levelFromPercent\s*\(\s*float\s+\w+\s*,"
        r"\s*float\s+okMinPercent\s*=\s*([+-]?\d+(?:\.\d+)?f?)\s*,"
        r"\s*float\s+lowMinPercent\s*=\s*([+-]?\d+(?:\.\d+)?f?)\s*\)"
    )
    matches = re.findall(pattern, text, re.S)
    if len(matches) != 1:
        raise ValueError(f"cannot read levelFromPercent defaults from {ESTIMATOR_HEADER}")
    ok_min = _parse_float_literal(matches[0][0], "okMinPercent", ESTIMATOR_HEADER)
    low_min = _parse_float_literal(matches[0][1], "lowMinPercent", ESTIMATOR_HEADER)
    return ok_min, low_min


def _parse_ino_const(text, name):
    matches = re.findall(rf"static\s+const\s+\w+\s+{name}\s*=\s*([^;]+);", text)
    if len(matches) != 1:
        raise ValueError(f"cannot read {name} from {FIRMWARE_SKETCH}")
    return matches[0].strip()


def load_constants(root=None):
    base = Path(root) if root is not None else Path(__file__).resolve().parent.parent
    header_text = _strip_line_comments((base / ESTIMATOR_HEADER).read_text(encoding="utf-8"))
    ino_text = _strip_line_comments((base / FIRMWARE_SKETCH).read_text(encoding="utf-8"))

    alkaline = _parse_profile(header_text, "alkalineAaX4Profile", "alkalineCurve",
                              "alkaline", "Alkaline AA x4")
    nimh = _parse_profile(header_text, "nimhAaX5Profile", "nimhCurve",
                          "nimh", "NiMH AA x5")
    header_ok, header_low = _parse_header_level_defaults(header_text)

    mah_light = _parse_float_literal(_parse_ino_const(ino_text, "MAH_PER_LIGHT_PUSH"),
                                     "MAH_PER_LIGHT_PUSH", FIRMWARE_SKETCH)
    mah_timer = _parse_float_literal(_parse_ino_const(ino_text, "MAH_PER_TIMER_WAKE"),
                                     "MAH_PER_TIMER_WAKE", FIRMWARE_SKETCH)
    mah_notify = _parse_float_literal(_parse_ino_const(ino_text, "MAH_PER_NOTIFY"),
                                      "MAH_PER_NOTIFY", FIRMWARE_SKETCH)
    mah_lock = _parse_float_literal(_parse_ino_const(ino_text, "MAH_PER_LOCK_CYCLE"),
                                    "MAH_PER_LOCK_CYCLE", FIRMWARE_SKETCH)
    level_ok = _parse_float_literal(_parse_ino_const(ino_text, "LEVEL_OK_MIN"),
                                    "LEVEL_OK_MIN", FIRMWARE_SKETCH)
    level_low = _parse_float_literal(_parse_ino_const(ino_text, "LEVEL_LOW_MIN"),
                                     "LEVEL_LOW_MIN", FIRMWARE_SKETCH)
    load_min = _parse_float_literal(_parse_ino_const(ino_text, "LOAD_CELL_MIN_V"),
                                    "LOAD_CELL_MIN_V", FIRMWARE_SKETCH)
    timer_us = _parse_uint_product(_parse_ino_const(ino_text, "TIMER_WAKEUP_US"),
                                   "TIMER_WAKEUP_US", FIRMWARE_SKETCH)
    if timer_us <= 0:
        raise ValueError(f"TIMER_WAKEUP_US must be > 0 in {FIRMWARE_SKETCH}")
    timer_wakes_per_day = Decimal("86400000000") / timer_us

    if level_ok != header_ok or level_low != header_low:
        raise ValueError(
            f"level thresholds differ between {ESTIMATOR_HEADER} "
            f"({header_ok}/{header_low}) and {FIRMWARE_SKETCH} ({level_ok}/{level_low})"
        )

    return EstimatorConstants(
        alkaline=alkaline,
        nimh=nimh,
        mah_per_light_push=mah_light,
        mah_per_timer_wake=mah_timer,
        mah_per_notify=mah_notify,
        mah_per_lock_cycle=mah_lock,
        level_ok_min=level_ok,
        level_low_min=level_low,
        load_cell_min_v=load_min,
        default_timer_wakes_per_day=timer_wakes_per_day,
    )


def divider_standing_drain_ma(top_ohm=DIVIDER_TOP_OHM, bottom_ohm=DIVIDER_BOTTOM_OHM):
    """Estimated divider standing current in mA at nominal pack voltage."""
    return DIVIDER_NOMINAL_PACK_V * Decimal(1000) / (top_ohm + bottom_ohm)


def _divider_ratio_and_error(top_ohm, bottom_ohm):
    ratio = (top_ohm + bottom_ohm) / bottom_ohm
    return ratio, 100 * (ratio / DIVIDER_DESIGN_RATIO - 1)


def timer_wake_derived_current_ma(constants):
    """Implied average active current (mA) from the placeholder cost and baseline duration."""
    return constants.mah_per_timer_wake * Decimal(3600) / ASSUMED_TIMER_WAKE_DURATION_S


def timer_wake_charge_mah(constants, duration_s):
    """Assumed per-wake charge (mAh) scaled linearly from the firmware placeholder."""
    duration = _to_decimal(duration_s)
    if not duration.is_finite() or not 0 <= duration <= MAX_TIMER_WAKE_DURATION_S:
        raise ValueError(
            f"INVALID timer_wake_duration_s: {duration_s!r} "
            f"(need a finite value >= 0 and <= {MAX_TIMER_WAKE_DURATION_S})"
        )
    return constants.mah_per_timer_wake * duration / ASSUMED_TIMER_WAKE_DURATION_S


def _to_decimal(value):
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        raise TypeError("bool is not a valid numeric value")
    return Decimal(str(value))


# ---------------------------------------------------------------------
# Exact mirror of firmware/battery_estimator.h
# ---------------------------------------------------------------------

def _float32(value):
    """Round an input or intermediate result to the firmware's float precision."""
    if isinstance(value, bool):
        raise TypeError("bool is not a valid numeric value")
    if isinstance(value, str):
        value = Decimal(value)
    if isinstance(value, Decimal) and value.is_snan():
        return float("nan")
    try:
        value = float(value)
        return struct.unpack("!f", struct.pack("!f", value))[0]
    except OverflowError:
        return -float("inf") if value < 0 else float("inf")


def percent_from_cell_volts(profile, cell_volts):
    v = _float32(cell_volts)
    if not isfinite(v):
        return Decimal(0)
    curve = profile.curve
    v0, p0 = _float32(curve[0].cell_volts), _float32(curve[0].percent)
    if v >= v0:
        return Decimal.from_float(p0)
    for i in range(1, len(curve)):
        v1, p1 = _float32(curve[i].cell_volts), _float32(curve[i].percent)
        if v >= v1:
            # Match the header's operation order and round after each operation.
            numerator = _float32(_float32(p0 - p1) * _float32(v - v1))
            offset = _float32(numerator / _float32(v0 - v1))
            return Decimal.from_float(_float32(p1 + offset))
        v0, p0 = v1, p1
    return Decimal.from_float(p0)


def percent_from_pack_volts(profile, pack_volts):
    v = _float32(pack_volts)
    if not isfinite(v) or profile.cells <= 0:
        return Decimal(0)
    return percent_from_cell_volts(profile, v / _float32(profile.cells))


def percent_from_consumed_mah(profile, consumed_mah):
    consumed = _float32(consumed_mah)
    cap = _float32(profile.capacity_mah)
    if not isfinite(consumed) or not isfinite(cap) or cap <= 0:
        return Decimal(0)
    if consumed <= 0:
        return Decimal(100)
    used_percent = _float32(_float32(100 * consumed) / cap)
    pct = _float32(100 - used_percent)
    return Decimal(0) if pct < 0 else Decimal.from_float(pct)


def estimate_percent(profile, rest_pack_volts, loaded_cell_volts, consumed_mah, load_cell_min_volts):
    loaded = _float32(loaded_cell_volts)
    load_min = _float32(load_cell_min_volts)
    if not isfinite(loaded):
        return Decimal(0)
    if loaded >= 0 and (not isfinite(load_min) or loaded < load_min):
        return Decimal(0)
    by_volts = percent_from_pack_volts(profile, rest_pack_volts)
    by_count = percent_from_consumed_mah(profile, consumed_mah)
    return by_volts if by_volts < by_count else by_count


def level_from_percent(pct, ok_min_percent=Decimal("40"), low_min_percent=Decimal("15")):
    p = _float32(pct)
    ok_min = _float32(ok_min_percent)
    low_min = _float32(low_min_percent)
    if not isfinite(p) or not isfinite(ok_min) or not isfinite(low_min):
        return Level.REPLACE
    if p >= ok_min:
        return Level.OK
    if p >= low_min:
        return Level.LOW
    return Level.REPLACE


# ---------------------------------------------------------------------
# Daily-use lifecycle replay simulation
# ---------------------------------------------------------------------

def _usage_pattern_scenarios(constants, sleep_ma, divider_drain_ma):
    t = constants.default_timer_wakes_per_day
    return (
        Scenario("Idle (timer only, notify off)", Decimal(0), t, Decimal(0),
                 sleep_ma=sleep_ma, divider_drain_ma=divider_drain_ma),
        Scenario("Light use (2 presses/day, notify off)", Decimal(2), t, Decimal(0),
                 sleep_ma=sleep_ma, divider_drain_ma=divider_drain_ma),
        Scenario("Moderate use (4 presses/day, notify off)", Decimal(4), t, Decimal(0),
                 sleep_ma=sleep_ma, divider_drain_ma=divider_drain_ma),
        Scenario("Heavy use (10 presses/day, notify off)", Decimal(10), t, Decimal(0),
                 sleep_ma=sleep_ma, divider_drain_ma=divider_drain_ma),
    )


def default_scenarios(constants, sleep_ma=Decimal(0), divider_drain_ma=Decimal(0)):
    t = constants.default_timer_wakes_per_day
    idle, light, moderate, heavy = _usage_pattern_scenarios(constants, sleep_ma, divider_drain_ma)
    return (
        idle,
        light,
        moderate,
        Scenario("Moderate use + 1 notify/day on Low", Decimal(4), t, Decimal(1),
                 sleep_ma=sleep_ma, divider_drain_ma=divider_drain_ma),
        Scenario("Moderate use + notify every timer wake", Decimal(4), t, t,
                 sleep_ma=sleep_ma, divider_drain_ma=divider_drain_ma),
        heavy,
        Scenario("Heavy use + notify every timer wake", Decimal(10), t, t,
                 sleep_ma=sleep_ma, divider_drain_ma=divider_drain_ma),
        Scenario("Infrequent timer (1 wake/day, notify off)", Decimal(4), Decimal(1), Decimal(0),
                 sleep_ma=sleep_ma, divider_drain_ma=divider_drain_ma),
        Scenario("Frequent timer (12 wakes/day, notify off)", Decimal(4), Decimal(12), Decimal(0),
                 sleep_ma=sleep_ma, divider_drain_ma=divider_drain_ma),
        Scenario("Frequent timer + notify every wake", Decimal(4), Decimal(12), Decimal(12),
                 sleep_ma=sleep_ma, divider_drain_ma=divider_drain_ma),
    )


def _first_day_matching(predicate, step_mah, target_mah):
    """Find the smallest integer day >= 1 where predicate(day) is True."""
    approx = int(target_mah / step_mah) + 1 if step_mah > 0 else 1
    if approx <= DAY_LOOP_THRESHOLD:
        day = 1
        while not predicate(day):
            day += 1
        return day
    lo = 1
    hi = max(1, approx)
    while not predicate(hi):
        hi *= 2
    while lo < hi:
        mid = (lo + hi) // 2
        if predicate(mid):
            hi = mid
        else:
            lo = mid + 1
    return lo


def _standing_daily_mah(current_ma):
    return _to_decimal(current_ma) * Decimal(24)


def _self_discharge_daily_mah(profile):
    rate = _to_decimal(profile.self_discharge_pct_per_month)
    if not rate.is_finite() or not 0 <= rate <= MAX_SELF_DISCHARGE_PCT:
        raise ValueError("INVALID self_discharge_pct_per_month (need a finite percentage from 0 to 100)")
    return profile.capacity_mah * rate / (Decimal(100) * SELF_DISCHARGE_MONTH_DAYS)


def _base_daily_mah(profile, scenario, constants):
    return (
        _standing_daily_mah(scenario.sleep_ma)
        + _standing_daily_mah(scenario.divider_drain_ma)
        + _to_decimal(scenario.light_presses_per_day) * constants.mah_per_light_push
        + _to_decimal(scenario.timer_wakes_per_day) * constants.mah_per_timer_wake
        + _to_decimal(scenario.lock_cycles_per_day) * constants.mah_per_lock_cycle
        + _self_discharge_daily_mah(profile)
    )


def _pack_volts_at_percent(profile, percent):
    """Invert the profile curve for the assumed no-load voltage at a given charge."""
    for upper, lower in zip(profile.curve, profile.curve[1:]):
        if percent >= lower.percent:
            fraction = (percent - lower.percent) / (upper.percent - lower.percent)
            return profile.cells * (lower.cell_volts + fraction * (upper.cell_volts - lower.cell_volts))
    return profile.cells * profile.curve[-1].cell_volts


def _assumed_loaded_cell_volts(profile, rest_pack_volts):
    return max(Decimal(0), rest_pack_volts / profile.cells - ASSUMED_LOAD_DROP_CELL_V)


def _estimate_from_consumption(profile, consumed, constants, voltage_scale=Decimal(1),
                               load_collapse_threshold_v=None):
    rest_pack_volts = Decimal(profile.cells) * profile.curve[0].cell_volts
    loaded_cell_volts = Decimal(-1)
    load_min = constants.load_cell_min_v
    if voltage_scale < 1 or load_collapse_threshold_v is not None:
        by_count = percent_from_consumed_mah(profile, consumed)
        modeled_rest_volts = _pack_volts_at_percent(profile, by_count)
        # An unbiased or high-reading voltage path cannot limit the modeled count.
        if voltage_scale < 1:
            rest_pack_volts = modeled_rest_volts * voltage_scale
        if load_collapse_threshold_v is not None:
            loaded_cell_volts = _assumed_loaded_cell_volts(profile, modeled_rest_volts)
            load_min = load_collapse_threshold_v
    pct = estimate_percent(profile, rest_pack_volts, loaded_cell_volts, consumed, load_min)
    return pct, level_from_percent(pct, constants.level_ok_min, constants.level_low_min)


def _divider_ratio_error(value):
    error = _to_decimal(value)
    if not error.is_finite() or not -100 < error <= MAX_CLI_VALUE:
        raise ValueError(f"need a finite percentage > -100 and <= {MAX_CLI_VALUE}")
    return error


def _divider_voltage_scale(error):
    return Decimal(100) / (100 + error)


def _derated_profile(profile, derating):
    rate = _to_decimal(derating)
    if not rate.is_finite() or not 0 <= rate < 100:
        raise ValueError("INVALID temperature_derating_pct (need a finite percentage >= 0 and < 100)")
    if rate:
        return replace(profile, capacity_mah=profile.capacity_mah * ((100 - rate) / 100))
    return profile


def simulate_lifecycle(profile, scenario, constants, *, temperature_derating_pct=Decimal(0),
                       divider_ratio_error_pct=Decimal(0), load_collapse_threshold_v=None,
                       start_charge_pct=Decimal(100)):
    """Replay a daily-use scenario through the mirrored battery estimator.

    Uses the estimator's coulomb-count path (rest pack voltage at the top of
    the profile curve so no unmeasured discharge voltage model is invented, and
    loaded_cell_volts = -1 to skip the under-load collapse check, matching
    door_lock.ino timer wakes). Notifications apply only once the level reaches
    Low or Replace, matching notifyBatteryIfNeeded(). Self-discharge adds the
    same daily charge loss in each phase, based on nominal capacity. An assumed
    temperature derating reduces the usable capacity for the coulomb count.
    With an assumed divider ratio error, the profile curve maps counted
    charge to resting voltage before applying the ratio error.
    With an assumed load-collapse threshold, the profile curve maps counted
    charge to the modeled loaded voltage after subtracting a fixed drop.
    With a starting charge below 100%, counted consumption starts at the
    corresponding initial offset. Day 0 means the estimator reports that level
    or a more severe level at installation.
    """
    for name, raw in (
        ("light_presses_per_day", scenario.light_presses_per_day),
        ("timer_wakes_per_day", scenario.timer_wakes_per_day),
        ("notifications_per_day", scenario.notifications_per_day),
        ("lock_cycles_per_day", scenario.lock_cycles_per_day),
        ("sleep_ma", scenario.sleep_ma),
        ("divider_drain_ma", scenario.divider_drain_ma),
    ):
        val = _to_decimal(raw)
        if not val.is_finite() or val < 0:
            raise ValueError(f"INVALID {name}: {raw!r} (need a finite value >= 0)")

    model_profile = _derated_profile(profile, temperature_derating_pct)

    start_charge = _to_decimal(start_charge_pct)
    if not start_charge.is_finite() or not 0 <= start_charge <= 100:
        raise ValueError("INVALID start_charge_pct (need a finite percentage from 0 to 100)")
    initial_consumed = model_profile.capacity_mah * (Decimal(100) - start_charge) / Decimal(100)

    voltage_scale = _divider_voltage_scale(_divider_ratio_error(divider_ratio_error_pct))
    base_daily = _base_daily_mah(profile, scenario, constants)
    notify_daily = _to_decimal(scenario.notifications_per_day) * constants.mah_per_notify
    low_daily = base_daily + notify_daily

    def eval_level(consumed):
        return _estimate_from_consumption(
            model_profile, consumed, constants, voltage_scale, load_collapse_threshold_v,
        )

    already_low = False
    if start_charge < 100:
        init_pct, init_lv = eval_level(initial_consumed)
        if init_lv == Level.REPLACE:
            return SimulationResult(
                scenario=scenario,
                profile=profile,
                ok_daily_mah=base_daily,
                low_daily_mah=low_daily,
                days_to_low=0,
                days_to_replace=0,
                percent_at_low=init_pct,
                percent_at_replace=init_pct,
                consumed_at_low=initial_consumed,
                consumed_at_replace=initial_consumed,
            )
        if init_lv == Level.LOW:
            already_low = True
            day_low = 0
            consumed_at_low = initial_consumed
            pct_at_low = init_pct
            consumed_after_low_day = initial_consumed

    if not already_low:
        count_only = voltage_scale >= 1 and load_collapse_threshold_v is None
        if base_daily <= 0 and (count_only or eval_level(initial_consumed)[1] == Level.OK):
            return SimulationResult(
                scenario=scenario,
                profile=profile,
                ok_daily_mah=Decimal(0),
                low_daily_mah=notify_daily,
                days_to_low=None,
                days_to_replace=None,
                percent_at_low=None,
                percent_at_replace=None,
                consumed_at_low=None,
                consumed_at_replace=None,
            )

        # Phase 1: replay days in OK state (no Low/Replace notifications yet).
        ok_budget = max(
            Decimal(0),
            model_profile.capacity_mah * (Decimal(100) - constants.level_ok_min) / Decimal(100) - initial_consumed,
        )
        day_low = _first_day_matching(
            lambda d: eval_level(initial_consumed + Decimal(d) * base_daily)[1] != Level.OK,
            base_daily,
            ok_budget,
        )
        consumed_at_low = initial_consumed + Decimal(day_low) * base_daily
        pct_at_low, lv_at_low = eval_level(consumed_at_low)

        if lv_at_low == Level.REPLACE:
            return SimulationResult(
                scenario=scenario,
                profile=profile,
                ok_daily_mah=base_daily,
                low_daily_mah=low_daily,
                days_to_low=day_low,
                days_to_replace=day_low,
                percent_at_low=pct_at_low,
                percent_at_replace=pct_at_low,
                consumed_at_low=consumed_at_low,
                consumed_at_replace=consumed_at_low,
            )

        # Same-day Low notifications after crossing into Low (mirroring door_lock.ino).
        consumed_after_low_day = consumed_at_low + notify_daily
        pct_after_low_day, lv_after_low_day = eval_level(consumed_after_low_day)
        if lv_after_low_day == Level.REPLACE:
            return SimulationResult(
                scenario=scenario,
                profile=profile,
                ok_daily_mah=base_daily,
                low_daily_mah=low_daily,
                days_to_low=day_low,
                days_to_replace=day_low,
                percent_at_low=pct_at_low,
                percent_at_replace=pct_after_low_day,
                consumed_at_low=consumed_at_low,
                consumed_at_replace=consumed_after_low_day,
            )

    if low_daily <= 0:
        return SimulationResult(
            scenario=scenario,
            profile=profile,
            ok_daily_mah=base_daily,
            low_daily_mah=low_daily,
            days_to_low=day_low,
            days_to_replace=None,
            percent_at_low=pct_at_low,
            percent_at_replace=None,
            consumed_at_low=consumed_at_low,
            consumed_at_replace=None,
        )

    # Phase 2: replay days in Low state (base events + Low/Replace notifications).
    replace_budget = model_profile.capacity_mah * (Decimal(100) - constants.level_low_min) / Decimal(100)
    remaining_budget = max(Decimal(0), replace_budget - consumed_after_low_day)
    extra_days = _first_day_matching(
        lambda m: eval_level(consumed_after_low_day + Decimal(m) * low_daily)[1] == Level.REPLACE,
        low_daily,
        remaining_budget,
    )
    day_replace = day_low + extra_days

    # Check whether base events alone or notifications pushed it into Replace on day_replace.
    consumed_mid = consumed_after_low_day + Decimal(extra_days - 1) * low_daily + base_daily
    pct_mid, lv_mid = eval_level(consumed_mid)
    if lv_mid == Level.REPLACE:
        consumed_at_replace, pct_at_replace = consumed_mid, pct_mid
    else:
        consumed_at_replace = consumed_mid + notify_daily
        pct_at_replace, _ = eval_level(consumed_at_replace)

    return SimulationResult(
        scenario=scenario,
        profile=profile,
        ok_daily_mah=base_daily,
        low_daily_mah=low_daily,
        days_to_low=day_low,
        days_to_replace=day_replace,
        percent_at_low=pct_at_low,
        percent_at_replace=pct_at_replace,
        consumed_at_low=consumed_at_low,
        consumed_at_replace=consumed_at_replace,
    )


def _fmt_num(value):
    d = _to_decimal(value).normalize()
    if d == 0:
        return "0"
    text = format(d, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _fmt_estimated_drain(value):
    return f"{value.normalize():.6g}"


def _format_divider_lines(scenario, divider_resistors):
    measured = divider_resistors != DIVIDER_DESIGN_RESISTORS
    estimated_ma = divider_standing_drain_ma(*divider_resistors)
    estimate_label = "resistor-based" if measured else "nominal"
    component_ma = _to_decimal(scenario.divider_drain_ma)
    sleep_ma = _to_decimal(scenario.sleep_ma)
    lines = []
    overridden = component_ma > 0 and component_ma != estimated_ma
    if measured or not overridden:
        status = ("included separately" if component_ma > 0
                  else "excluded (pass --divider-drain to include)")
        top_ohm, bottom_ohm = divider_resistors
        ratio_details = f"ratio {DIVIDER_DESIGN_RATIO:.2f}"
        if measured:
            ratio, error = _divider_ratio_and_error(top_ohm, bottom_ohm)
            ratio_details = (f"ratio {ratio.normalize():.6g}, "
                             f"error {error.normalize():+.6g}% vs. {DIVIDER_DESIGN_RATIO:.2f}")
        if overridden:
            status = "overridden by --divider-drain-ma"
        top_kohm, bottom_kohm, total_kohm = (
            f"{value / 1000:.6g}" for value in (top_ohm, bottom_ohm, top_ohm + bottom_ohm)
        )
        nominal_v = _fmt_num(DIVIDER_NOMINAL_PACK_V)
        lines.append(
            f"    Divider standing drain (analysis estimate, {top_kohm}k+{bottom_kohm}k = {total_kohm}k, "
            f"{ratio_details}, {nominal_v} V nominal): "
            f"{_fmt_estimated_drain(estimated_ma)} mA | "
            f"{_fmt_estimated_drain(_standing_daily_mah(estimated_ma))} mAh/day {status}."
        )
    if overridden:
        lines.append(
            "    Divider standing drain component (custom analysis input): "
            f"{_fmt_estimated_drain(component_ma)} mA | "
            f"{_fmt_estimated_drain(_standing_daily_mah(component_ma))} mAh/day "
            f"included separately ({estimate_label} estimate {_fmt_estimated_drain(estimated_ma)} mA)."
        )
    separate_component = component_ma > 0
    if not separate_component and 0 < sleep_ma < estimated_ma:
        lines.append(
            f"    Divider/board split unavailable for sleep input {_fmt_num(sleep_ma)} mA. "
            f"The input is below the unrounded {estimate_label} divider estimate."
        )
        return lines

    divider_ma = component_ma if separate_component else (estimated_ma if sleep_ma else Decimal(0))
    shares = _displayed_standing_shares(sleep_ma, divider_ma, separate_component)
    daily_shares = _displayed_standing_shares(
        _standing_daily_mah(sleep_ma), _standing_daily_mah(divider_ma), separate_component
    )
    details = ", ".join(
        f"{label} {current.normalize():g} mA ({daily.normalize():g} mAh/day)"
        for label, current, daily in zip(("divider share", "board share", "total"), shares, daily_shares)
    )
    lines.append(f"    Divider/board split (analysis estimate): {details}.")
    return lines


def _displayed_standing_shares(sleep, divider, separate_component):
    # Round the estimated component first so the displayed parts reconcile.
    divider = Decimal(_fmt_estimated_drain(divider))
    if separate_component:
        return divider, sleep, sleep + divider
    divider = min(divider, sleep)
    return divider, sleep - divider, sleep


def _format_sleep_sensitivity(scenario, constants, profiles, divider_resistors):
    divider_ma = _to_decimal(scenario.divider_drain_ma)
    columns_header = ("Board sleep input (mA) | Total standing drain incl. divider (mAh/day)"
                      if divider_ma > 0 else "Sleep input (mA) | Sleep drain (mAh/day)")
    displayed_divider_daily = Decimal(_fmt_estimated_drain(_standing_daily_mah(divider_ma)))
    lines = [
        "  U4 sleep-current sensitivity (analysis inputs with placeholder event costs) — Low / Replace (days)",
        f"    {columns_header} | " + " | ".join(p.label for p in profiles),
    ]
    for current in SLEEP_SENSITIVITY_MA:
        variant = replace(scenario, sleep_ma=current)
        daily_drain = _standing_daily_mah(current) + displayed_divider_daily
        columns = [str(current), _fmt_num(daily_drain)]
        for profile in profiles:
            result = simulate_lifecycle(profile, variant, constants)
            columns.append(f"{result.days_to_low} / {result.days_to_replace}")
        lines.append("    " + " | ".join(columns))
    lines.extend(_format_divider_lines(scenario, divider_resistors))
    return lines


def _format_temperature_sensitivity(scenario, results, constants, derating_by_profile):
    lines = [
        "  Temperature sensitivity (capacity derating assumptions) — Low / Replace (days)",
        "    Profile | Nominal (20–25 °C) | Winter (0 °C) | Summer (40 °C)",
    ]
    for nominal in results:
        days = _temperature_transition_days(scenario, nominal, constants, derating_by_profile)
        lines.append("    " + " | ".join([nominal.profile.label, *days]))
    return lines


def _temperature_transition_days(scenario, nominal, constants, derating_by_profile):
    profile = nominal.profile
    days = [_format_transition_days(nominal)]
    for rate in derating_by_profile[profile.key]:
        result = (simulate_lifecycle(profile, scenario, constants, temperature_derating_pct=rate)
                  if rate else nominal)
        days.append(_format_transition_days(result))
    return days


def _format_day_pair(days):
    return " / ".join("unbounded" if day is None else str(day) for day in days)


def _format_day_shift(days, baseline):
    shifts = ["n/a" if None in (current, base) else f"{current - base:+d}"
              for current, base in zip(days, baseline)]
    return f"{_format_day_pair(days)} ({' / '.join(shifts)})"


def _format_transition_days(result):
    return _format_day_pair((result.days_to_low, result.days_to_replace))


def _format_transition_shift(result, nominal):
    return _format_day_shift(
        (result.days_to_low, result.days_to_replace),
        (nominal.days_to_low, nominal.days_to_replace),
    )


def _format_divider_ratio_sensitivity(results_by_scenario, constants, profiles, errors, *, resistor_error=Decimal(0)):
    errors = sorted({Decimal(0), *errors})
    scales = [_divider_voltage_scale(error) for error in errors]
    headers = " | ".join(
        f"{error.normalize():+.6g}% (resistor pair)" if error and error == resistor_error
        else f"{error.normalize():+}%" if error else "0%"
        for error in errors
    )
    ratios = " | ".join(f"{DIVIDER_DESIGN_RATIO * (100 + error) / 100:.6g}" for error in errors)
    lines = [
        "Divider-ratio error sensitivity (analysis assumptions)",
        f"  Actual ratio = {DIVIDER_DESIGN_RATIO:.2f} × (1 + assumed error / 100). "
        "The estimator uses the design ratio, so positive error makes the pack read low.",
        "  Voltage-based estimate at U5 pack input points (% with change from 0% error in percentage points)",
        f"    Profile | True pack voltage (V) | {headers}",
        f"    Assumed actual ratio | | {ratios}",
    ]
    for profile in profiles:
        for voltage in U5_PACK_VOLTS:
            baseline = percent_from_pack_volts(profile, voltage)
            percents = [percent_from_pack_volts(profile, voltage * scale) for scale in scales]
            cells = [f"{pct:.1f}% ({pct - baseline:+.1f} pp)" for pct in percents]
            lines.append("    " + " | ".join([profile.label, str(voltage), *cells]))

    lines.extend([
        "  Low / Replace days at nominal capacity (estimates with change from 0% error in days)",
        "  Assumed resting voltage follows the profile curve at the counted charge. "
        "The estimator takes the lower of voltage-based and counted percentages.",
        "  Uses the report's placeholder event costs, sleep, divider drain and self-discharge. "
        "The under-load check is skipped.",
        f"    Scenario | Profile | {headers}",
    ])
    for scenario, results in results_by_scenario:
        for nominal in results:
            cells = []
            for error in errors:
                result = (simulate_lifecycle(nominal.profile, scenario, constants, divider_ratio_error_pct=error)
                          if error else nominal)
                cells.append(_format_transition_shift(result, nominal))
            lines.append("    " + " | ".join([scenario.name, nominal.profile.label, *cells]))
    return "\n".join(lines)


def _format_load_collapse_sensitivity(scenarios, constants, profiles, thresholds):
    default = constants.load_cell_min_v
    thresholds = sorted({default, *thresholds})
    headers = " | ".join(f"{value} V/cell (assumed)" for value in thresholds)
    lines = [
        "Load-collapse threshold sensitivity (analysis assumptions)",
        f"  Comparison uses the firmware value of {default} V/cell as the baseline assumption.",
        f"  Assumed drop under load: {ASSUMED_LOAD_DROP_CELL_V} V/cell from resting voltage.",
        "  Estimated percentage at U5 resting pack voltages with zero counted consumption "
        "(change from baseline in percentage points)",
        f"    Profile | Resting pack voltage (V) | Assumed loaded voltage (V/cell) | {headers}",
    ]
    for profile in profiles:
        for voltage in U5_PACK_VOLTS:
            loaded = _assumed_loaded_cell_volts(profile, voltage)
            baseline = estimate_percent(profile, voltage, loaded, 0, default)
            percents = [estimate_percent(profile, voltage, loaded, 0, threshold)
                        for threshold in thresholds]
            cells = [f"{pct:.1f}% ({pct - baseline:+.1f} pp)" for pct in percents]
            lines.append("    " + " | ".join([profile.label, str(voltage), str(loaded), *cells]))

    lines.extend([
        "  Estimated Low / Replace days at nominal capacity (change from baseline in days)",
        "  Assumes a load check each day, using the profile curve at the counted charge to model "
        "loaded voltage. Collapse sets the estimate to 0% and can cross both levels on the same day.",
        "  Uses the report's placeholder event costs, sleep, divider drain and self-discharge. "
        "The assumed check adds zero daily drain.",
        f"    Scenario | Profile | {headers}",
    ])
    for scenario in scenarios:
        for profile in profiles:
            nominal = simulate_lifecycle(profile, scenario, constants, load_collapse_threshold_v=default)
            cells = []
            for threshold in thresholds:
                result = (simulate_lifecycle(profile, scenario, constants, load_collapse_threshold_v=threshold)
                          if threshold != default else nominal)
                cells.append(_format_transition_shift(result, nominal))
            lines.append("    " + " | ".join([scenario.name, profile.label, *cells]))
    return "\n".join(lines)


def _format_timer_wake_duration_sensitivity(results_by_scenario, constants, custom_sleep_ma,
                                            divider_drain_ma, durations):
    baseline_s = ASSUMED_TIMER_WAKE_DURATION_S
    durations = sorted({baseline_s, *durations})
    headers = " | ".join(
        f"{_fmt_num(duration)} s (baseline)" if duration == baseline_s else f"{_fmt_num(duration)} s (assumed)"
        for duration in durations
    )
    wake_charges = [timer_wake_charge_mah(constants, duration) for duration in durations]
    derived_ma = timer_wake_derived_current_ma(constants)
    scenario_rates = {scenario.timer_wakes_per_day for scenario, _ in results_by_scenario}
    table_timer_wakes = (next(iter(scenario_rates)) if len(scenario_rates) == 1
                         else constants.default_timer_wakes_per_day)
    sleep_inputs = set(SLEEP_SENSITIVITY_MA)
    if custom_sleep_ma is not None:
        sleep_inputs.add(custom_sleep_ma)
    if divider_drain_ma > 0:
        sleep_label = "standing drain incl. divider"
        share_label = "timer % / standing %"
        columns_header = "Board sleep input (mA) | Total standing drain incl. divider (mAh/day)"
    else:
        sleep_label = "deep-sleep standing drain"
        share_label = "timer % / sleep %"
        columns_header = "Sleep input (mA) | Sleep drain (mAh/day)"

    placeholder_mah = _fmt_num(constants.mah_per_timer_wake)
    baseline_text = _fmt_num(baseline_s)
    default_wakes_text = _fmt_num(constants.default_timer_wakes_per_day)
    table_wakes_text = _fmt_num(table_timer_wakes)
    lines = [
        "Timer wake duration sensitivity (analysis assumptions)",
        f"  Firmware placeholder: {placeholder_mah} mAh per timer wake "
        f"(firmware/door_lock.ino, docs/POWER_BUDGET.md); default {default_wakes_text} wakes/day.",
        f"  Assumption: {placeholder_mah} mAh placeholder represents a {baseline_text} s active wake duration "
        f"(derived average wake current: {_fmt_estimated_drain(derived_ma)} mA = "
        f"{placeholder_mah} mAh / ({baseline_text} s / 3600 s/h); not a measurement).",
        f"  Assumption: for a stated duration d, assumed wake charge = {placeholder_mah} mAh × (d / {baseline_text} s), "
        f"so {baseline_text} s reproduces the firmware placeholder cost.",
        "  Standing deep-sleep drain uses the tool's existing 24 h framing; active wake time is not subtracted from 24 h.",
        f"  Timer wakes vs {sleep_label} at {table_wakes_text} timer wakes/day "
        f"({share_label} of combined drain)",
        f"    {columns_header} | {headers}",
        "    Assumed wake charge (mAh/wake) | | " + " | ".join(_fmt_estimated_drain(q) for q in wake_charges),
        "    Timer wake drain (mAh/day) | | "
        + " | ".join(_fmt_estimated_drain(table_timer_wakes * q) for q in wake_charges),
    ]
    displayed_divider_daily = Decimal(_fmt_estimated_drain(_standing_daily_mah(divider_drain_ma)))
    for current in sorted(sleep_inputs):
        standing_daily = _standing_daily_mah(current) + _standing_daily_mah(divider_drain_ma)
        standing_text = _fmt_num(_standing_daily_mah(current) + displayed_divider_daily)
        current_text = str(current) if current in SLEEP_SENSITIVITY_MA else _fmt_num(current)
        cells = []
        for charge in wake_charges:
            timer_daily = table_timer_wakes * charge
            combined = timer_daily + standing_daily
            if combined > 0:
                timer_pct = (Decimal(100) * timer_daily / combined).quantize(Decimal("0.1"))
                sleep_pct = Decimal("100.0") - timer_pct
                cells.append(f"{timer_pct:.1f}% / {sleep_pct:.1f}%")
            else:
                cells.append("n/a")
        lines.append("    " + " | ".join([current_text, standing_text, *cells]))

    lines.extend([
        "  Scenario OK-phase daily drain (mAh/day; timer wake share of OK-phase drain)",
        "  Includes each scenario's timer wake rate, light presses, lock cycles, sleep, divider drain and self-discharge.",
        f"    Scenario | Profile | {headers}",
    ])
    for scenario, results in results_by_scenario:
        for nominal in results:
            cells = []
            for duration, charge in zip(durations, wake_charges):
                variant = constants if duration == baseline_s else replace(constants, mah_per_timer_wake=charge)
                ok_daily = _base_daily_mah(nominal.profile, scenario, variant)
                timer_daily = _to_decimal(scenario.timer_wakes_per_day) * charge
                if ok_daily > 0:
                    share_pct = (Decimal(100) * timer_daily / ok_daily).quantize(Decimal("0.1"))
                    cells.append(f"{_fmt_estimated_drain(ok_daily)} ({share_pct:.1f}%)")
                else:
                    cells.append("0 (n/a)")
            lines.append("    " + " | ".join([scenario.name, nominal.profile.label, *cells]))

    lines.extend([
        "  Estimated Low / Replace days at nominal capacity (change from baseline in days)",
        "  Uses each report scenario's placeholder event costs, notifications, sleep, divider drain and self-discharge.",
        f"    Scenario | Profile | {headers}",
    ])
    for scenario, results in results_by_scenario:
        for nominal in results:
            cells = []
            for duration, charge in zip(durations, wake_charges):
                if duration == baseline_s:
                    result = nominal
                else:
                    variant = replace(constants, mah_per_timer_wake=charge)
                    result = simulate_lifecycle(nominal.profile, scenario, variant)
                cells.append(_format_transition_shift(result, nominal))
            lines.append("    " + " | ".join([scenario.name, nominal.profile.label, *cells]))
    return "\n".join(lines)


def _longer_replace_profile(alkaline_days, nimh_days):
    if alkaline_days == nimh_days:
        return "equal"
    if alkaline_days is None or (nimh_days is not None and alkaline_days > nimh_days):
        return "alkaline"
    return "nimh"


def _format_int_ranges(values):
    if not values:
        return "none"
    ranges = []
    start = prev = values[0]
    for value in values[1:]:
        if value == prev + 1:
            prev = value
        else:
            ranges.append(str(start) if start == prev else f"{start}–{prev}")
            start = prev = value
    ranges.append(str(start) if start == prev else f"{start}–{prev}")
    return ", ".join(ranges)


def _storage_consumed_mah(profile, storage_months, storage_divider_ma):
    daily_mah = _self_discharge_daily_mah(profile) + _standing_daily_mah(storage_divider_ma)
    return daily_mah * (storage_months * SELF_DISCHARGE_MONTH_DAYS)


def _effective_start_charge_pct(profile, start_charge_pct, storage_months, storage_divider_ma):
    if storage_months == 0:
        return start_charge_pct
    storage_consumed = _storage_consumed_mah(profile, storage_months, storage_divider_ma)
    if storage_consumed == 0:
        return start_charge_pct
    # The simulator applies estimator rounding after adding in-use consumption.
    storage_loss_pct = storage_consumed * Decimal(100) / profile.capacity_mah
    return max(Decimal(0), start_charge_pct - storage_loss_pct)


def _summarize_profile_crossover(base_scenario, constants, profiles, derating_by_profile,
                                 press_range=CROSSOVER_LIGHT_PRESS_RANGE,
                                 temperature_indices=(0, 1, 2),
                                 start_charge_pct=Decimal(100),
                                 extra_light_presses_per_day=Decimal(0),
                                 storage_months=Decimal(0),
                                 storage_divider_ma=None,
                                 load_collapse_threshold_v=None,
                                 divider_ratio_error_pct=Decimal(0)):
    alkaline, nimh = profiles
    presses = tuple(press_range)
    cache = {}
    if storage_divider_ma is None and storage_months > 0:
        storage_divider_ma = divider_standing_drain_ma()

    def days_for(profile, rate):
        key = (profile.key, rate)
        if key not in cache:
            effective_start = _effective_start_charge_pct(
                profile, start_charge_pct, storage_months, storage_divider_ma,
            )
            cache[key] = [
                simulate_lifecycle(
                    profile,
                    replace(
                        base_scenario,
                        light_presses_per_day=Decimal(count) + extra_light_presses_per_day,
                    ),
                    constants,
                    temperature_derating_pct=rate,
                    start_charge_pct=effective_start,
                    load_collapse_threshold_v=load_collapse_threshold_v,
                    divider_ratio_error_pct=divider_ratio_error_pct,
                ).days_to_replace
                for count in presses
            ]
        return cache[key]

    alk_rates = (Decimal(0), *derating_by_profile[alkaline.key])
    nimh_rates = (Decimal(0), *derating_by_profile[nimh.key])
    series = tuple(
        (days_for(alkaline, alk_rates[index]), days_for(nimh, nimh_rates[index]))
        for index in temperature_indices
    )
    summaries = []
    for alk_days, nimh_days in series:
        alk_longer = []
        nimh_longer = []
        equal = []
        crossovers = []
        prev_leader = None
        pending_ties = []
        for count, alk, nimh_d in zip(presses, alk_days, nimh_days):
            outcome = _longer_replace_profile(alk, nimh_d)
            if outcome == "alkaline":
                alk_longer.append(count)
            elif outcome == "nimh":
                nimh_longer.append(count)
            else:
                equal.append(count)
                if prev_leader is not None:
                    pending_ties.append(count)
                continue
            if prev_leader is not None and outcome != prev_leader:
                if pending_ties:
                    crossovers.append(f"{count} (equal at {_format_int_ranges(pending_ties)})")
                else:
                    crossovers.append(str(count))
            pending_ties = []
            prev_leader = outcome
        summaries.append((
            _format_int_ranges(alk_longer),
            _format_int_ranges(nimh_longer),
            _format_int_ranges(equal),
            ", ".join(crossovers) if crossovers else "none",
        ))
    return tuple(summaries)


def _selected_temperature_days(scenario, profile, constants, derating_by_profile, selected_indices,
                               start_charge_pct=Decimal(100), load_collapse_threshold_v=None,
                               divider_ratio_error_pct=Decimal(0)):
    rates = (Decimal(0), *derating_by_profile[profile.key])
    cache = {}
    days = []
    for index in selected_indices:
        rate = rates[index]
        if rate not in cache:
            cache[rate] = _format_transition_days(
                simulate_lifecycle(
                    profile, scenario, constants,
                    temperature_derating_pct=rate,
                    start_charge_pct=start_charge_pct,
                    load_collapse_threshold_v=load_collapse_threshold_v,
                    divider_ratio_error_pct=divider_ratio_error_pct,
                )
            )
        days.append(cache[rate])
    return days


def _join_prose_list(items):
    if len(items) <= 1:
        return items[0] if items else ""
    return ", ".join(items[:-1]) + " and " + items[-1]


def _fmt_resistor_pair(pair):
    return f"{_fmt_num(pair[0])}/{_fmt_num(pair[1])}"


def _resistor_variant(variant, resistor):
    """Scenario and ratio error (%) for a stated resistor pair (None keeps the report baseline)."""
    if resistor is None:
        return variant, Decimal(0)
    _, _, estimate, error = resistor
    if _to_decimal(variant.divider_drain_ma) > 0:
        variant = replace(variant, divider_drain_ma=estimate)
    return variant, error


def _format_profile_comparison(scenarios, constants, profiles, derating_by_profile,
                               compare_sleep_ma=(), compare_temperatures=(),
                               compare_usage_patterns=(),
                               compare_start_charge_pcts=(),
                               compare_divider_drain_ma=(),
                               compare_notification_cadences=(),
                               compare_held_button_cycles=(),
                               compare_storage_months=(),
                               storage_divider_ma=None,
                               compare_timer_wake_duration_s=(),
                               compare_load_collapse_threshold_v=(),
                               compare_divider_resistors=()):
    winter, summer = DERATING_TEMPERATURES_C
    all_temperatures = (
        ("nominal", "Nominal (20–25 °C)", "20–25 °C", None),
        ("winter", f"Winter ({winter} °C)", f"{winter} °C", 0),
        ("summer", f"Summer ({summer} °C)", f"{summer} °C", 1),
    )
    valid_temperatures = {key for key, _, _, _ in all_temperatures}
    selected_temp_keys = set()
    for raw in compare_temperatures:
        if not isinstance(raw, str) or raw not in valid_temperatures:
            raise ValueError(
                f"INVALID compare_temperature: {raw!r} (need one of: nominal, winter, summer)"
            )
        selected_temp_keys.add(raw)

    has_filtered_temperatures = bool(selected_temp_keys) and len(selected_temp_keys) < len(all_temperatures)
    selected_indices = tuple(
        index for index, (key, _, _, _) in enumerate(all_temperatures)
        if not has_filtered_temperatures or key in selected_temp_keys
    )
    selected_temps = tuple(all_temperatures[index] for index in selected_indices)
    temperatures = tuple(label for _, label, _, _ in selected_temps)

    usage_pattern_keys = ("idle", "light", "moderate", "heavy")
    valid_usage_patterns = set(usage_pattern_keys)
    selected_usage_keys = set()
    for raw in compare_usage_patterns:
        if not isinstance(raw, str) or raw not in valid_usage_patterns:
            raise ValueError(
                f"INVALID compare_usage_pattern: {raw!r} (need one of: idle, light, moderate, heavy)"
            )
        selected_usage_keys.add(raw)

    validated_sleep = []
    for raw in compare_sleep_ma:
        try:
            val = _to_decimal(raw)
        except (DecimalException, TypeError) as exc:
            raise ValueError(
                f"INVALID compare_sleep_ma: {raw!r} (need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            ) from exc
        if not val.is_finite() or not 0 <= val <= MAX_CLI_VALUE:
            raise ValueError(
                f"INVALID compare_sleep_ma: {raw!r} (need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            )
        validated_sleep.append(val)

    validated_divider = []
    for raw in compare_divider_drain_ma:
        try:
            val = _to_decimal(raw)
        except (DecimalException, TypeError) as exc:
            raise ValueError(
                f"INVALID compare_divider_drain_ma: {raw!r} (need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            ) from exc
        if not val.is_finite() or not 0 <= val <= MAX_CLI_VALUE:
            raise ValueError(
                f"INVALID compare_divider_drain_ma: {raw!r} (need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            )
        validated_divider.append(val)

    validated_start_charges = []
    for raw in compare_start_charge_pcts:
        try:
            val = _to_decimal(raw)
        except (DecimalException, TypeError) as exc:
            raise ValueError(
                f"INVALID compare_start_charge_pct: {raw!r} (need a finite percentage from 0 to 100)"
            ) from exc
        if not val.is_finite() or not 0 <= val <= 100:
            raise ValueError(
                f"INVALID compare_start_charge_pct: {raw!r} (need a finite percentage from 0 to 100)"
            )
        validated_start_charges.append(val)

    validated_cadences = []
    for raw in compare_notification_cadences:
        try:
            val = _to_decimal(raw)
        except (DecimalException, TypeError) as exc:
            raise ValueError(
                f"INVALID compare_notification_cadence: {raw!r} "
                f"(need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            ) from exc
        if not val.is_finite() or not 0 <= val <= MAX_CLI_VALUE:
            raise ValueError(
                f"INVALID compare_notification_cadence: {raw!r} "
                f"(need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            )
        validated_cadences.append(val)

    validated_held_button = []
    for raw in compare_held_button_cycles:
        try:
            val = _to_decimal(raw)
        except (DecimalException, TypeError) as exc:
            raise ValueError(
                f"INVALID compare_held_button_cycles: {raw!r} "
                f"(need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            ) from exc
        if not val.is_finite() or not 0 <= val <= MAX_CLI_VALUE:
            raise ValueError(
                f"INVALID compare_held_button_cycles: {raw!r} "
                f"(need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            )
        validated_held_button.append(val)

    validated_storage = []
    for raw in compare_storage_months:
        try:
            val = _to_decimal(raw)
        except (DecimalException, TypeError) as exc:
            raise ValueError(
                f"INVALID compare_storage_months: {raw!r} "
                f"(need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            ) from exc
        if not val.is_finite() or not 0 <= val <= MAX_CLI_VALUE:
            raise ValueError(
                f"INVALID compare_storage_months: {raw!r} "
                f"(need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            )
        validated_storage.append(val)

    if storage_divider_ma is None:
        validated_storage_divider = divider_standing_drain_ma()
    else:
        try:
            validated_storage_divider = _to_decimal(storage_divider_ma)
        except (DecimalException, TypeError) as exc:
            raise ValueError(
                f"INVALID storage_divider_ma: {storage_divider_ma!r} "
                f"(need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            ) from exc
        if not validated_storage_divider.is_finite() or not 0 <= validated_storage_divider <= MAX_CLI_VALUE:
            raise ValueError(
                f"INVALID storage_divider_ma: {storage_divider_ma!r} "
                f"(need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            )

    validated_wake_durations = []
    for raw in compare_timer_wake_duration_s:
        try:
            val = _to_decimal(raw)
        except (DecimalException, TypeError) as exc:
            raise ValueError(
                f"INVALID compare_timer_wake_duration_s: {raw!r} "
                f"(need a finite value >= 0 and <= {MAX_TIMER_WAKE_DURATION_S})"
            ) from exc
        if not val.is_finite() or not 0 <= val <= MAX_TIMER_WAKE_DURATION_S:
            raise ValueError(
                f"INVALID compare_timer_wake_duration_s: {raw!r} "
                f"(need a finite value >= 0 and <= {MAX_TIMER_WAKE_DURATION_S})"
            )
        validated_wake_durations.append(val)

    validated_collapse = []
    for raw in compare_load_collapse_threshold_v:
        try:
            val = _to_decimal(raw)
        except (DecimalException, TypeError) as exc:
            raise ValueError(
                f"INVALID compare_load_collapse_threshold_v: {raw!r} "
                f"(need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            ) from exc
        if not val.is_finite() or not 0 <= val <= MAX_CLI_VALUE:
            raise ValueError(
                f"INVALID compare_load_collapse_threshold_v: {raw!r} "
                f"(need a finite value >= 0 and <= {MAX_CLI_VALUE})"
            )
        validated_collapse.append(val)

    validated_resistors = []
    for pair in compare_divider_resistors:
        try:
            top, bottom = (_to_decimal(part) for part in pair)
            valid = all(part.is_finite() and 0 < part <= MAX_CLI_VALUE for part in (top, bottom))
            if valid:
                estimate = divider_standing_drain_ma(top, bottom)
                _, error = _divider_ratio_and_error(top, bottom)
                error = _divider_ratio_error(error)
                valid = estimate <= MAX_CLI_VALUE
        except (DecimalException, TypeError, ValueError) as exc:
            raise ValueError(
                f"INVALID compare_divider_resistors: {pair!r} "
                f"(need finite top and bottom values > 0 and <= {MAX_CLI_VALUE})"
            ) from exc
        if not valid:
            raise ValueError(
                f"INVALID compare_divider_resistors: {pair!r} "
                f"(need finite top and bottom values > 0 and <= {MAX_CLI_VALUE})"
            )
        validated_resistors.append((top, bottom, estimate, error))

    report_base = scenarios[0]
    base_sleep_ma = _to_decimal(report_base.sleep_ma)
    base_divider_ma = _to_decimal(report_base.divider_drain_ma)
    has_usage_patterns = bool(selected_usage_keys)
    if has_usage_patterns:
        all_usage_scenarios = _usage_pattern_scenarios(constants, base_sleep_ma, base_divider_ma)
        compared_scenarios = tuple(
            scenario for key, scenario in zip(usage_pattern_keys, all_usage_scenarios)
            if key in selected_usage_keys
        )
    else:
        compared_scenarios = tuple(scenarios)

    base = compared_scenarios[0]
    sleep_currents = sorted({base_sleep_ma, *validated_sleep})
    has_extra_sleep = len(sleep_currents) > 1 or any(
        val != _to_decimal(scenario.sleep_ma) for scenario in compared_scenarios for val in validated_sleep
    )
    divider_drains = sorted({base_divider_ma, *validated_divider})
    has_extra_divider = len(divider_drains) > 1 or any(
        val != _to_decimal(scenario.divider_drain_ma) for scenario in compared_scenarios for val in validated_divider
    )
    start_charges = sorted({Decimal(100), *validated_start_charges}, reverse=True)
    has_extra_start_charge = len(start_charges) > 1
    base_notify = _to_decimal(base.notifications_per_day)
    scenario_baseline_cadences = {_to_decimal(scenario.notifications_per_day) for scenario in compared_scenarios}
    notification_cadences = sorted({base_notify, *validated_cadences})
    has_extra_cadence = len(notification_cadences) > 1 or any(
        val != _to_decimal(scenario.notifications_per_day)
        for scenario in compared_scenarios
        for val in validated_cadences
    )
    held_button_cycles = sorted({Decimal(0), *validated_held_button})
    has_extra_held_button = len(held_button_cycles) > 1
    storage_months = sorted({Decimal(0), *validated_storage})
    has_extra_storage = len(storage_months) > 1
    baseline_wake_s = ASSUMED_TIMER_WAKE_DURATION_S
    timer_wake_durations = sorted({baseline_wake_s, *validated_wake_durations})
    has_extra_wake_duration = len(timer_wake_durations) > 1
    wake_variants = []
    for duration in timer_wake_durations:
        if duration == baseline_wake_s:
            wake_variants.append((duration, constants.mah_per_timer_wake, constants))
        else:
            wake_charge = timer_wake_charge_mah(constants, duration)
            wake_variants.append((duration, wake_charge, replace(constants, mah_per_timer_wake=wake_charge)))
    wake_variants = tuple(wake_variants)
    # None is the default count-only baseline (no load-collapse check).
    # Stating only the firmware threshold is the nominal case and reproduces the default output.
    collapse_thresholds = [
        None,
        *sorted({val for val in validated_collapse if val != constants.load_cell_min_v}),
    ]
    has_extra_collapse = len(collapse_thresholds) > 1
    # None is the default (report) divider baseline. Stating only the nominal design pair is
    # the nominal case and reproduces the default output.
    resistor_variants = [
        None,
        *sorted(
            {pair for pair in validated_resistors if pair[:2] != DIVIDER_DESIGN_RESISTORS},
            key=lambda pair: (pair[0], pair[1]),
        ),
    ]
    has_extra_resistors = len(resistor_variants) > 1
    has_scenario_override = has_extra_cadence or has_extra_held_button
    usage_notification_note = "" if has_extra_cadence else ", zero notifications"

    lines = [
        "Battery profile comparison (estimates only, based on placeholder event costs) — Low / Replace (days)",
        (
            f"  Uses the stated usage-pattern inputs ({_fmt_num(constants.default_timer_wakes_per_day)} "
            f"timer wakes/day from firmware{usage_notification_note} and zero lock cycles), "
            "the report's sleep and divider inputs, and each profile's "
            "self-discharge and temperature derating assumptions."
            if has_usage_patterns
            else "  Uses each report scenario's usage, sleep and divider inputs and each profile's "
            "self-discharge and temperature derating assumptions."
        ),
    ]
    if has_usage_patterns:
        usage_heading = "Usage pattern compared" if len(compared_scenarios) == 1 else "Usage patterns compared"
        if has_scenario_override:
            usage_heading = f"Baseline {usage_heading.lower()}"
        lines.append(f"  {usage_heading}: {', '.join(scenario.name for scenario in compared_scenarios)}.")
    if has_extra_sleep:
        divider_ma = base_divider_ma
        has_nonzero_divider = divider_ma > 0 or has_extra_divider
        if has_extra_divider:
            sleep_col_header = (
                "Board sleep input (mA) | Divider drain (mA) | Total standing drain incl. divider (mAh/day)"
            )
        else:
            sleep_col_header = (
                "Board sleep input (mA) | Total standing drain incl. divider (mAh/day)"
                if divider_ma > 0 else "Sleep input (mA) | Sleep drain (mAh/day)"
            )
        crossover_sleep_col = "Board sleep input (mA)" if has_nonzero_divider else "Sleep input (mA)"
        sleep_list = ", ".join(
            f"{_fmt_num(current)} mA (baseline)" if current == base_sleep_ma else f"{_fmt_num(current)} mA"
            for current in sleep_currents
        )
        if has_extra_divider:
            lines.append(
                "  Sleep currents compared (board sleep inputs; combined with each compared divider drain): "
                f"{sleep_list}."
            )
        elif divider_ma > 0:
            lines.append(
                f"  Sleep currents compared (board sleep inputs; separate divider drain included): {sleep_list}."
            )
        else:
            lines.append(f"  Sleep currents compared: {sleep_list}.")
    if has_extra_divider:
        all_dividers = set(divider_drains)
        all_dividers.update(_to_decimal(scenario.divider_drain_ma) for scenario in compared_scenarios)
        divider_labels = {divider: _fmt_estimated_drain(divider) for divider in all_dividers}
        if len(set(divider_labels.values())) < len(divider_labels):
            # Distinct inputs must stay distinguishable when estimates round alike.
            divider_labels = {divider: str(divider) for divider in all_dividers}
        divider_list = ", ".join(
            f"{divider_labels[divider]} mA (baseline)"
            if divider == base_divider_ma else f"{divider_labels[divider]} mA"
            for divider in divider_drains
        )
        lines.append(f"  Divider standing drains compared: {divider_list}.")
        lines.append(
            "  Nonzero divider drain is added separately to the sleep input (board-only sleep); "
            "0 mA excludes a separate divider component."
        )
    if has_extra_start_charge:
        start_charge_list = ", ".join(
            f"{_fmt_num(pct)}% (baseline)" if pct == 100 else f"{_fmt_num(pct)}%"
            for pct in start_charges
        )
        lines.append(f"  Starting charges compared: {start_charge_list}.")
        lines.append(
            "  Starting charge offsets counted consumption at installation; "
            "Day 0 means the estimator reports that level or a more severe level at installation."
        )
    if has_extra_cadence:
        if len(scenario_baseline_cadences) == 1:
            cadence_list = ", ".join(
                f"{_fmt_num(cadence)}/day (baseline)" if cadence == base_notify else f"{_fmt_num(cadence)}/day"
                for cadence in notification_cadences
            )
            lines.append(f"  Notification cadences compared (attempts/day once Low/Replace): {cadence_list}.")
        else:
            stated_list = ", ".join(f"{_fmt_num(cadence)}/day" for cadence in sorted(set(validated_cadences)))
            lines.append(
                "  Notification cadences compared (attempts/day once Low/Replace): "
                f"each scenario's baseline plus {stated_list}."
            )
        lines.append(
            f"  Each assumed notification attempt adds {_fmt_num(constants.mah_per_notify)} mAh "
            "from the placeholder notification cost, starting on the day the estimator reaches Low."
        )
        lines.append("  The cadence column gives the notification rate used for each row.")
    if has_extra_held_button:
        held_list = ", ".join(
            f"{_fmt_num(cycles)}/day (baseline)" if cycles == 0 else f"{_fmt_num(cycles)}/day"
            for cycles in held_button_cycles
        )
        lines.append(
            "  Held-button drains compared (extra light-press wake cycles/day, limitation #117): "
            f"{held_list}."
        )
        lines.append(
            f"  Each assumed extra wake cycle adds {_fmt_num(constants.mah_per_light_push)} mAh "
            "from the placeholder light-press cost on top of each baseline scenario's light presses/day."
        )
    if has_extra_storage:
        storage_list = ", ".join(
            f"{_fmt_num(months)} months (baseline)" if months == 0
            else f"{_fmt_num(months)} {'month' if months == 1 else 'months'}"
            for months in storage_months
        )
        lines.append(f"  Storage periods compared: {storage_list}.")
        if has_extra_start_charge:
            lines.append(
                "  Storage uses only each profile's self-discharge and divider standing drain "
                f"({_fmt_estimated_drain(validated_storage_divider)} mA) over "
                f"{SELF_DISCHARGE_MONTH_DAYS}-day months; with compared starting charges, "
                "storage loss adds to each stated starting-charge offset before installation."
            )
        else:
            lines.append(
                "  Storage uses only each profile's self-discharge and divider standing drain "
                f"({_fmt_estimated_drain(validated_storage_divider)} mA) over "
                f"{SELF_DISCHARGE_MONTH_DAYS}-day months, starting from full nominal capacity."
            )
            lines.append(
                "  Post-storage starting charge offsets counted consumption at installation; "
                "Day 0 means the estimator reports that level or a more severe level at installation."
            )
        profile_pair = " / ".join(profile.label for profile in profiles)
        post_storage_entries = []
        for months in storage_months:
            pcts = " / ".join(
                f"{percent_from_consumed_mah(profile, _storage_consumed_mah(profile, months, validated_storage_divider)):.2f}%"
                for profile in profiles
            )
            unit = "month" if months == 1 else "months"
            post_storage_entries.append(f"{_fmt_num(months)} {unit} {pcts}")
        lines.append(
            f"  Post-storage starting charge from 100% ({profile_pair}): "
            + ", ".join(post_storage_entries) + "."
        )
    if has_extra_wake_duration:
        placeholder_mah = _fmt_num(constants.mah_per_timer_wake)
        baseline_text = _fmt_num(baseline_wake_s)
        derived_ma = timer_wake_derived_current_ma(constants)
        wake_duration_list = ", ".join(
            f"{_fmt_num(duration)} s ({_fmt_num(charge)} mAh/wake, baseline)"
            if duration == baseline_wake_s
            else f"{_fmt_num(duration)} s ({_fmt_num(charge)} mAh/wake)"
            for duration, charge, _ in wake_variants
        )
        lines.append(f"  Timer wake durations compared: {wake_duration_list}.")
        lines.append(
            f"  Assumption: {placeholder_mah} mAh placeholder represents a {baseline_text} s active wake duration "
            f"(derived average wake current: {_fmt_num(derived_ma)} mA = "
            f"{placeholder_mah} mAh / ({baseline_text} s / 3600 s/h); not a measurement)."
        )
        lines.append(
            f"  Assumed wake charge = {placeholder_mah} mAh × (d / {baseline_text} s), "
            f"so {baseline_text} s reproduces the firmware placeholder cost; "
            "standing deep-sleep drain keeps the 24 h framing."
        )
    if has_extra_collapse:
        collapse_list = ", ".join(
            "none (default, count only)" if threshold is None else f"{_fmt_num(threshold)} V/cell"
            for threshold in collapse_thresholds
        )
        lines.append(f"  Load-collapse thresholds compared: {collapse_list}.")
        lines.append(
            f"  Assumption: with a stated threshold, a load check each day models loaded voltage from the "
            f"profile curve at the counted charge minus {ASSUMED_LOAD_DROP_CELL_V} V/cell; collapse sets the "
            f"estimate to 0%. The firmware value is {_fmt_num(constants.load_cell_min_v)} V/cell. "
            "The assumed check adds zero daily drain."
        )
    if has_extra_resistors:
        resistor_list = ", ".join(
            "report (default)" if pair is None else _fmt_resistor_pair(pair)
            for pair in resistor_variants
        )
        lines.append(f"  Divider resistor pairs compared (top/bottom): {resistor_list}.")
        lines.append(
            "  Assumption: a stated pair sets the divider ratio error relative to the "
            f"{DIVIDER_DESIGN_RATIO} design ratio (as with --divider-top-ohm/--divider-bottom-ohm); where a "
            "separate divider drain component is included, that component becomes the pair's resistor-based "
            "estimate. Total sleep inputs without a separate component keep their stated drain."
        )
    if has_filtered_temperatures:
        temp_heading = "Temperature compared" if len(selected_temps) == 1 else "Temperatures compared"
        lines.append(f"  {temp_heading}: {', '.join(temperatures)}.")
        derating_notes = []
        for profile in profiles:
            profile_rates = derating_by_profile[profile.key]
            parts = [
                f"{_fmt_num(Decimal(0) if rate_idx is None else profile_rates[rate_idx])}% at {temp_text}"
                for _, _, temp_text, rate_idx in selected_temps
            ]
            derating_notes.append(f"{profile.label} {', '.join(parts)}")
        lines.append(f"  Applied temperature derating: {'; '.join(derating_notes)}.")

    table_headers = ["Baseline scenario" if has_scenario_override else "Scenario"]
    if has_extra_sleep:
        table_headers.append(sleep_col_header)
    elif has_extra_divider:
        table_headers.append("Divider drain (mA) | Divider drain (mAh/day)")
    if has_extra_start_charge:
        table_headers.append("Starting charge (%)")
    if has_extra_cadence:
        table_headers.append("Notification cadence (attempts/day) | Added drain once Low/Replace (mAh/day)")
    if has_extra_held_button:
        table_headers.append("Extra light-press wake cycles/day | Extra drain (mAh/day)")
    if has_extra_storage:
        table_headers.append("Storage months")
    if has_extra_wake_duration:
        table_headers.append("Timer wake duration (s) | Timer wake drain (mAh/day)")
    if has_extra_collapse:
        table_headers.append("Load-collapse threshold (V/cell)")
    if has_extra_resistors:
        table_headers.append("Divider resistors top/bottom (ohm)")
    table_headers.append("Temperature")
    table_headers.extend(profile.label for profile in profiles)
    lines.append("    " + " | ".join(table_headers))

    for scenario in compared_scenarios:
        scenario_sleep_ma = _to_decimal(scenario.sleep_ma)
        scenario_currents = sorted({scenario_sleep_ma, *validated_sleep}) if has_extra_sleep else [scenario_sleep_ma]
        scenario_divider_ma = _to_decimal(scenario.divider_drain_ma)
        scenario_dividers = (
            sorted({scenario_divider_ma, *validated_divider})
            if has_extra_divider else [scenario_divider_ma]
        )
        scenario_notify = _to_decimal(scenario.notifications_per_day)
        scenario_cadences = (
            sorted({scenario_notify, *validated_cadences})
            if has_extra_cadence else [scenario_notify]
        )
        for current in scenario_currents:
            for divider in scenario_dividers:
                if has_extra_sleep:
                    displayed_divider_daily = Decimal(_fmt_estimated_drain(_standing_daily_mah(divider)))
                    daily_drain = _standing_daily_mah(current) + displayed_divider_daily
                for pct in start_charges:
                    for cadence in scenario_cadences:
                        for extra_cycles in held_button_cycles:
                            if (current == scenario_sleep_ma and divider == scenario_divider_ma
                                    and cadence == scenario_notify and extra_cycles == 0):
                                variant = scenario
                            else:
                                variant = replace(
                                    scenario,
                                    light_presses_per_day=(
                                        _to_decimal(scenario.light_presses_per_day) + extra_cycles
                                        if extra_cycles else scenario.light_presses_per_day
                                    ),
                                    sleep_ma=current,
                                    divider_drain_ma=divider,
                                    notifications_per_day=cadence,
                                )
                            for months in storage_months:
                                for duration, wake_charge, duration_constants in wake_variants:
                                    for resistor, collapse in product(resistor_variants, collapse_thresholds):
                                        row_variant, row_error = _resistor_variant(variant, resistor)
                                        days_by_profile = [
                                            _selected_temperature_days(
                                                row_variant, profile, duration_constants, derating_by_profile,
                                                selected_indices,
                                                start_charge_pct=_effective_start_charge_pct(
                                                    profile, pct, months, validated_storage_divider,
                                                ),
                                                load_collapse_threshold_v=collapse,
                                                divider_ratio_error_pct=row_error,
                                            )
                                            for profile in profiles
                                        ]
                                        for temperature, *days in zip(temperatures, *days_by_profile):
                                            row = [scenario.name]
                                            # A stated resistor pair replaces the divider drain actually used.
                                            shown_divider = _to_decimal(row_variant.divider_drain_ma)
                                            if has_extra_divider:
                                                shown_label = (divider_labels.get(shown_divider)
                                                               or _fmt_estimated_drain(shown_divider))
                                            if has_extra_sleep and has_extra_divider:
                                                shown_daily = _standing_daily_mah(current) + Decimal(
                                                    _fmt_estimated_drain(_standing_daily_mah(shown_divider))
                                                )
                                                row.extend([
                                                    _fmt_num(current),
                                                    shown_label,
                                                    _fmt_num(shown_daily),
                                                ])
                                            elif has_extra_sleep:
                                                shown_daily = _standing_daily_mah(current) + Decimal(
                                                    _fmt_estimated_drain(_standing_daily_mah(shown_divider))
                                                )
                                                row.extend([_fmt_num(current), _fmt_num(shown_daily)])
                                            elif has_extra_divider:
                                                row.extend([
                                                    shown_label,
                                                    _fmt_estimated_drain(_standing_daily_mah(shown_divider)),
                                                ])
                                            if has_extra_start_charge:
                                                row.append(f"{_fmt_num(pct)}%")
                                            if has_extra_cadence:
                                                row.extend([
                                                    _fmt_num(cadence),
                                                    _fmt_num(cadence * constants.mah_per_notify),
                                                ])
                                            if has_extra_held_button:
                                                row.extend([
                                                    _fmt_num(extra_cycles),
                                                    _fmt_num(extra_cycles * constants.mah_per_light_push),
                                                ])
                                            if has_extra_storage:
                                                row.append(_fmt_num(months))
                                            if has_extra_wake_duration:
                                                row.extend([
                                                    _fmt_num(duration),
                                                    _fmt_num(
                                                        _to_decimal(scenario.timer_wakes_per_day) * wake_charge
                                                    ),
                                                ])
                                            if has_extra_collapse:
                                                row.append("none" if collapse is None else _fmt_num(collapse))
                                            if has_extra_resistors:
                                                row.append("report" if resistor is None else _fmt_resistor_pair(resistor))
                                            row.extend([temperature, *days])
                                            lines.append("    " + " | ".join(row))

    lo, hi = CROSSOVER_LIGHT_PRESS_RANGE.start, CROSSOVER_LIGHT_PRESS_RANGE.stop - 1
    step = CROSSOVER_LIGHT_PRESS_RANGE.step
    alkaline, nimh = profiles
    temp_suffix = (
        (" at the compared temperature." if len(selected_temps) == 1 else " at the compared temperatures.")
        if has_filtered_temperatures
        else "."
    )
    compared_parts = []
    report_parts = []
    if has_extra_sleep:
        compared_parts.append("sleep currents")
    else:
        report_parts.append("sleep")
    if has_extra_divider:
        compared_parts.append("divider drains")
    else:
        report_parts.append("divider")
    if has_extra_start_charge:
        compared_parts.append("starting charges")
    if has_extra_cadence:
        compared_parts.append("notification cadences")
    if has_extra_held_button:
        compared_parts.append("held-button drains")
    if has_extra_storage:
        compared_parts.append("storage periods")
    if has_extra_wake_duration:
        compared_parts.append("timer wake durations")
    if has_extra_collapse:
        compared_parts.append("load-collapse thresholds")
    if has_extra_resistors:
        compared_parts.append("divider resistor pairs")
    report_parts.extend(("self-discharge", "temperature derating"))
    if compared_parts:
        crossover_inputs = (
            f"and the compared {_join_prose_list(compared_parts)} plus the report's "
            f"{_join_prose_list(report_parts)} inputs"
        )
    else:
        crossover_inputs = f"and the report's {_join_prose_list(report_parts)} inputs"
    notify_clause = (
        "" if has_extra_cadence
        else f"notify {_fmt_num(base.notifications_per_day)}/day on Low/Replace, "
    )
    lines.extend([
        "",
        "Profile crossover summary (estimates only, based on placeholder event costs) — days to Replace",
        f"  Sweeps {lo}–{hi} light presses/day (step {step}) with "
        f"timer {_fmt_num(base.timer_wakes_per_day)}/day, "
        + notify_clause
        + f"lock {_fmt_num(base.lock_cycles_per_day)}/day, "
        + crossover_inputs
        + temp_suffix,
        f"  Reports press counts where each profile has the longer days-to-Replace "
        f"(unbounded > finite) and any press count where the longer profile switches "
        f"within {lo}–{hi} presses/day.",
    ])
    if has_extra_held_button:
        lines.append(
            "  Each row adds the stated extra held-button wake cycles/day "
            "on top of the swept light presses/day."
        )
    if has_extra_storage:
        storage_note = (
            "Each row adds the stated storage period's loss (from each profile's self-discharge "
            f"and {_fmt_estimated_drain(validated_storage_divider)} mA storage divider drain) "
            "to the stated starting-charge offset before installation."
            if has_extra_start_charge else
            "Each row starts each profile from its post-storage charge "
            "(from each profile's self-discharge and "
            f"{_fmt_estimated_drain(validated_storage_divider)} mA storage divider drain)."
        )
        lines.append(f"  {storage_note}")
    if has_extra_wake_duration:
        lines.append(
            "  Each row scales the placeholder timer wake cost linearly from the "
            f"{_fmt_num(baseline_wake_s)} s baseline ({_fmt_num(constants.mah_per_timer_wake)} mAh/wake)."
        )
    crossover_headers = []
    if has_extra_sleep:
        crossover_headers.append(crossover_sleep_col)
    if has_extra_divider:
        crossover_headers.append("Divider drain (mA)")
    if has_extra_start_charge:
        crossover_headers.append("Starting charge (%)")
    if has_extra_cadence:
        crossover_headers.append("Notification cadence (attempts/day)")
    if has_extra_held_button:
        crossover_headers.append("Extra light-press wake cycles/day")
    if has_extra_storage:
        crossover_headers.append("Storage months")
    if has_extra_wake_duration:
        crossover_headers.append("Timer wake duration (s)")
    if has_extra_collapse:
        crossover_headers.append("Load-collapse threshold (V/cell)")
    if has_extra_resistors:
        crossover_headers.append("Divider resistors top/bottom (ohm)")
    crossover_headers.extend([
        "Temperature",
        f"{alkaline.label} longer (presses/day)",
        f"{nimh.label} longer (presses/day)",
        "Equal (presses/day)",
        "Crossover (presses/day)",
    ])
    lines.append("    " + " | ".join(crossover_headers))

    crossover_currents = sleep_currents if has_extra_sleep else [base_sleep_ma]
    crossover_dividers = divider_drains if has_extra_divider else [base_divider_ma]
    crossover_cadences = notification_cadences if has_extra_cadence else [base_notify]
    for current in crossover_currents:
        for divider in crossover_dividers:
            for pct in start_charges:
                for cadence in crossover_cadences:
                    if (current == base_sleep_ma and divider == base_divider_ma
                            and cadence == base_notify):
                        variant = base
                    else:
                        variant = replace(
                            base, sleep_ma=current, divider_drain_ma=divider,
                            notifications_per_day=cadence,
                        )
                    for extra_cycles in held_button_cycles:
                        for months in storage_months:
                            for duration, _, duration_constants in wake_variants:
                                for resistor, collapse in product(resistor_variants, collapse_thresholds):
                                    row_variant, row_error = _resistor_variant(variant, resistor)
                                    summaries = _summarize_profile_crossover(
                                        row_variant, duration_constants, profiles, derating_by_profile,
                                        temperature_indices=selected_indices,
                                        start_charge_pct=pct,
                                        extra_light_presses_per_day=extra_cycles,
                                        storage_months=months,
                                        storage_divider_ma=validated_storage_divider,
                                        load_collapse_threshold_v=collapse,
                                        divider_ratio_error_pct=row_error,
                                    )
                                    for temperature, summary in zip(temperatures, summaries):
                                        row = []
                                        if has_extra_sleep:
                                            row.append(_fmt_num(current))
                                        if has_extra_divider:
                                            shown_divider = _to_decimal(row_variant.divider_drain_ma)
                                            row.append(divider_labels.get(shown_divider)
                                                       or _fmt_estimated_drain(shown_divider))
                                        if has_extra_start_charge:
                                            row.append(f"{_fmt_num(pct)}%")
                                        if has_extra_cadence:
                                            row.append(_fmt_num(cadence))
                                        if has_extra_held_button:
                                            row.append(_fmt_num(extra_cycles))
                                        if has_extra_storage:
                                            row.append(_fmt_num(months))
                                        if has_extra_wake_duration:
                                            row.append(_fmt_num(duration))
                                        if has_extra_collapse:
                                            row.append("none" if collapse is None else _fmt_num(collapse))
                                        if has_extra_resistors:
                                            row.append("report" if resistor is None else _fmt_resistor_pair(resistor))
                                        row.extend((temperature, *summary))
                                        lines.append("    " + " | ".join(row))
    return "\n".join(lines)


def _format_usage_patterns(constants, profiles, sleep_ma, divider_drain_ma):
    timer_wakes = _fmt_num(constants.default_timer_wakes_per_day)
    lines = [
        "Usage pattern sensitivity (estimates only, based on placeholder event costs) — Low / Replace (days)",
        f"  All patterns use {timer_wakes} timer wakes/day from firmware, zero notifications and zero lock cycles.",
        "  Uses the report's sleep, divider and self-discharge inputs at nominal capacity (20–25 °C).",
        "    Usage pattern | " + " | ".join(profile.label for profile in profiles),
    ]
    for scenario in _usage_pattern_scenarios(constants, sleep_ma, divider_drain_ma):
        days = [_format_transition_days(simulate_lifecycle(profile, scenario, constants)) for profile in profiles]
        lines.append("    " + " | ".join([scenario.name, *days]))
    return "\n".join(lines)


def _weekly_consumption(day, weekday_mah, weekend_mah):
    weeks, remaining = divmod(day, 7)
    return (
        weeks * (5 * weekday_mah + 2 * weekend_mah)
        + min(remaining, 5) * weekday_mah
        + max(0, remaining - 5) * weekend_mah
    )


def _weekly_transition_days(profile, weekday, weekend, constants, *, temperature_derating_pct=Decimal(0)):
    model_profile = _derated_profile(profile, temperature_derating_pct)
    weekday_mah = _base_daily_mah(profile, weekday, constants)
    weekend_mah = _base_daily_mah(profile, weekend, constants)
    weekly_mah = 5 * weekday_mah + 2 * weekend_mah
    if weekly_mah <= 0:
        return "unbounded / unbounded"

    def level_on_day(day):
        consumed = _weekly_consumption(day, weekday_mah, weekend_mah)
        return _estimate_from_consumption(model_profile, consumed, constants)[1]

    # The average seeds the search. Threshold checks use the actual days elapsed.
    daily_average = weekly_mah / 7
    ok_budget = model_profile.capacity_mah * (100 - constants.level_ok_min) / 100
    low_budget = model_profile.capacity_mah * (100 - constants.level_low_min) / 100
    low_day = _first_day_matching(lambda day: level_on_day(day) != Level.OK, daily_average, ok_budget)
    replace_day = _first_day_matching(lambda day: level_on_day(day) == Level.REPLACE, daily_average, low_budget)
    return f"{low_day} / {replace_day}"


def _weekly_rhythms(constants, sleep_ma, divider_drain_ma):
    _, light, moderate, _ = _usage_pattern_scenarios(constants, sleep_ma, divider_drain_ma)
    weekend_busy = replace(light, light_presses_per_day=Decimal(8))
    weekend_same_total = replace(light, light_presses_per_day=Decimal(9))
    return {
        "flat": ("Flat moderate", moderate, moderate),
        "weekend-heavy": ("Weekend-heavy", light, weekend_busy),
        "same-total": ("Weekend-heavy (same total as flat moderate)", light, weekend_same_total),
    }


def _format_weekly_rhythm(constants, profiles, sleep_ma, divider_drain_ma, *, derating_by_profile=None):
    timer_wakes = _fmt_num(constants.default_timer_wakes_per_day)
    rhythms = tuple(_weekly_rhythms(constants, sleep_ma, divider_drain_ma).values())
    lines = [
        "Weekly usage rhythm (estimates only, based on placeholder event costs) — Low / Replace (days)",
        "  Each week starts Monday with five weekdays followed by two weekend days.",
        f"  Uses {timer_wakes} timer wakes/day from firmware, zero notifications and zero lock cycles.",
        "  Uses the report's sleep and divider inputs and both profiles' configured "
        "self-discharge at nominal capacity (20–25 °C).",
        "    Rhythm | Presses/weekday | Presses/weekend day | Presses/week | "
        + " | ".join(profile.label for profile in profiles),
    ]
    nominal_by_rhythm = []
    for name, weekday, weekend in rhythms:
        weekday_presses = weekday.light_presses_per_day
        weekend_presses = weekend.light_presses_per_day
        weekly_presses = 5 * weekday_presses + 2 * weekend_presses
        days = [_weekly_transition_days(profile, weekday, weekend, constants) for profile in profiles]
        nominal_by_rhythm.append(days)
        lines.append(f"    {name} | {weekday_presses} | {weekend_presses} | {weekly_presses} | " + " | ".join(days))

    show_temperature = derating_by_profile and any(any(rates) for rates in derating_by_profile.values())
    if show_temperature:
        winter, summer = DERATING_TEMPERATURES_C
        lines.extend([
            "  Temperature sensitivity (capacity derating assumptions) — Low / Replace (days)",
            "    Uses the same weekday/weekend press counts, timer, sleep, divider and "
            "nominal-capacity self-discharge assumptions; derating scales usable capacity only.",
        ])
        for profile in profiles:
            rates = derating_by_profile[profile.key]
            assumptions = ", ".join(
                f"{_fmt_num(rate)}% at {temperature} °C"
                for temperature, rate in zip(DERATING_TEMPERATURES_C, rates)
            )
            lines.append(f"    {profile.label}: {assumptions}")
        lines.append(
            f"    Rhythm | Profile | Nominal (20–25 °C) | Winter ({winter} °C) | Summer ({summer} °C)"
        )
        for (name, weekday, weekend), nominal_days in zip(rhythms, nominal_by_rhythm):
            for profile, nominal in zip(profiles, nominal_days):
                days = [nominal]
                for rate in derating_by_profile[profile.key]:
                    days.append(
                        _weekly_transition_days(
                            profile, weekday, weekend, constants, temperature_derating_pct=rate,
                        )
                        if rate else nominal
                    )
                lines.append("    " + " | ".join([name, profile.label, *days]))
    return "\n".join(lines)


def _away_scenario(scenario):
    return replace(
        scenario,
        light_presses_per_day=Decimal(0),
        notifications_per_day=Decimal(0),
        lock_cycles_per_day=Decimal(0),
    )


def _week_day_counts(day):
    weeks, remaining = divmod(day, 7)
    return 5 * weeks + min(remaining, 5), 2 * weeks + max(0, remaining - 5)


def _format_year_profile(constants, profiles, rhythm, seasons, derating_by_profile, away_months=()):
    name, weekday, weekend = rhythm
    winter, summer = DERATING_TEMPERATURES_C
    temperatures = {None: "Nominal (20–25 °C)", winter: f"Winter ({winter} °C)",
                    summer: f"Summer ({summer} °C)"}
    away_month_set = frozenset(away_months)
    for month in away_month_set:
        if isinstance(month, bool) or not isinstance(month, int) or not 1 <= month <= YEAR_PROFILE_MONTHS:
            raise ValueError(
                f"INVALID away_month: {month!r} (need an integer month from 1 to {YEAR_PROFILE_MONTHS})"
            )
    sorted_away_months = sorted(away_month_set)
    away_scenario = _away_scenario(weekday)
    daily_drains = [
        (
            _base_daily_mah(profile, weekday, constants),
            _base_daily_mah(profile, weekend, constants),
            _base_daily_mah(profile, away_scenario, constants),
        )
        for profile in profiles
    ]
    lines = [
        "Year profile (estimates only, based on assumptions and placeholder event costs)",
        f"  {name}: {weekday.light_presses_per_day} presses/weekday, "
        f"{weekend.light_presses_per_day} presses/weekend day, "
        f"{weekday.timer_wakes_per_day} timer wakes/day from firmware, zero notifications and lock cycles.",
    ]
    if sorted_away_months:
        label = "Away month" if len(sorted_away_months) == 1 else "Away months"
        month_list = ", ".join(map(str, sorted_away_months))
        lines.append(
            f"  {label}: {month_list} (timer wakes only: 0 light presses/day, zero notifications and lock cycles; "
            "sleep, divider, self-discharge and seasonal derating continue)."
        )
    lines.extend([
        f"  Months are {SELF_DISCHARGE_MONTH_DAYS} days each. Month 1 starts on Monday, "
        "and the weekly rhythm continues across month boundaries.",
        "  Uses the report's sleep and divider inputs. Seasonal derating applies to usable capacity "
        "for the stated months. Accumulated drain carries across months.",
        "  Percentages are month-end estimates. Crossings show the first month at or below each level.",
    ])
    for profile in profiles:
        cold, hot = derating_by_profile[profile.key]
        lines.append(
            f"  {profile.label} assumptions: {_fmt_num(profile.self_discharge_pct_per_month)}% "
            f"of nominal capacity lost to self-discharge per {SELF_DISCHARGE_MONTH_DAYS} days, "
            f"{_fmt_num(cold)}% winter and {_fmt_num(hot)}% summer derating."
        )
    if sorted_away_months:
        lines.append("    Month | Assumed temperature | Usage | " + " | ".join(profile.label for profile in profiles))
    else:
        lines.append("    Month | Assumed temperature | " + " | ".join(profile.label for profile in profiles))
    low_months = ["not reached"] * len(profiles)
    replace_months = low_months.copy()
    month_days = int(SELF_DISCHARGE_MONTH_DAYS)
    active_weekdays = 0
    active_weekends = 0
    away_days = 0
    for month, season in enumerate(seasons, start=1):
        day = month * month_days
        is_away = month in away_month_set
        if sorted_away_months:
            if is_away:
                away_days += month_days
            else:
                end_wd, end_we = _week_day_counts(day)
                start_wd, start_we = _week_day_counts(day - month_days)
                active_weekdays += end_wd - start_wd
                active_weekends += end_we - start_we
            row = [str(month), temperatures[season], "Away (timer only)" if is_away else "Active"]
        else:
            row = [str(month), temperatures[season]]
        for index, (profile, (weekday_mah, weekend_mah, away_mah)) in enumerate(zip(profiles, daily_drains)):
            cold, hot = derating_by_profile[profile.key]
            derating = {None: Decimal(0), winter: cold, summer: hot}[season]
            model_profile = _derated_profile(profile, derating)
            if sorted_away_months:
                consumed = (
                    active_weekdays * weekday_mah
                    + active_weekends * weekend_mah
                    + away_days * away_mah
                )
            else:
                consumed = _weekly_consumption(day, weekday_mah, weekend_mah)
            percent, level = _estimate_from_consumption(model_profile, consumed, constants)
            row.append(f"{percent:.2f}%")
            # Capacity is fixed within each month, so the month-end level captures
            # any crossing that occurred that month, even if a later month recovers.
            if level != Level.OK and low_months[index] == "not reached":
                low_months[index] = str(month)
            if level == Level.REPLACE and replace_months[index] == "not reached":
                replace_months[index] = str(month)
        lines.append("    " + " | ".join(row))
    summary_prefix = " | — | — | " if sorted_away_months else " | — | "
    lines.append("    First Low month" + summary_prefix + " | ".join(low_months))
    lines.append("    First Replace month" + summary_prefix + " | ".join(replace_months))
    return "\n".join(lines)


def _year_profile_daily_drains(profile, weekday, weekend, away_scenario, away_days, constants):
    weekday_mah = _base_daily_mah(profile, weekday, constants)
    weekend_mah = _base_daily_mah(profile, weekend, constants)
    if away_days == 0:
        return weekday_mah, weekend_mah
    away_mah = _base_daily_mah(profile, away_scenario, constants)
    if away_days == YEAR_PROFILE_DAYS:
        return away_mah, away_mah
    active_days = YEAR_PROFILE_DAYS - away_days
    return (
        (active_days * weekday_mah + away_days * away_mah) / YEAR_PROFILE_DAYS,
        (active_days * weekend_mah + away_days * away_mah) / YEAR_PROFILE_DAYS,
    )


def _year_profile_transition_days(profile, weekday_mah, weekend_mah, seasons, derating, constants):
    if 5 * weekday_mah + 2 * weekend_mah <= 0:
        return None, None
    month_days = int(SELF_DISCHARGE_MONTH_DAYS)
    winter, summer = DERATING_TEMPERATURES_C
    cold, hot = derating
    derating_for = {None: Decimal(0), winter: cold, summer: hot}
    month_profiles = [_derated_profile(profile, derating_for[season]) for season in seasons]

    def first_crossing(predicate):
        earliest = None
        for month_index, model_profile in enumerate(month_profiles):
            def month_end_matches(year):
                end_day = (YEAR_PROFILE_MONTHS * year + month_index + 1) * month_days
                consumed = _weekly_consumption(end_day, weekday_mah, weekend_mah)
                return predicate(_estimate_from_consumption(model_profile, consumed, constants)[1])

            hi = 0
            while not month_end_matches(hi):
                hi = 1 if hi == 0 else hi * 2
            lo = 0 if hi == 0 else hi // 2
            while lo < hi:
                mid = (lo + hi) // 2
                if month_end_matches(mid):
                    hi = mid
                else:
                    lo = mid + 1
            start_day = (YEAR_PROFILE_MONTHS * lo + month_index) * month_days + 1
            for day in range(start_day, start_day + month_days):
                consumed = _weekly_consumption(day, weekday_mah, weekend_mah)
                if predicate(_estimate_from_consumption(model_profile, consumed, constants)[1]):
                    if earliest is None or day < earliest:
                        earliest = day
                    break
        return earliest

    return (
        first_crossing(lambda level: level != Level.OK),
        first_crossing(lambda level: level == Level.REPLACE),
    )


def _format_year_away_period(constants, profiles, rhythm, seasons, derating_by_profile, away_days):
    name, weekday, weekend = rhythm
    away_scenario = _away_scenario(weekday)
    sorted_days = sorted({Decimal(0), *away_days})
    baseline = [
        _year_profile_transition_days(
            profile,
            *_year_profile_daily_drains(profile, weekday, weekend, away_scenario, Decimal(0), constants),
            seasons, derating_by_profile[profile.key], constants,
        )
        for profile in profiles
    ]
    timer_wakes = _fmt_num(weekday.timer_wakes_per_day)
    lines = [
        "Year-profile holiday away period (estimates only, from existing assumptions and placeholder event costs) "
        "— Low / Replace (days)",
        f"  Uses the year-profile rhythm ({name}: {weekday.light_presses_per_day} presses/weekday, "
        f"{weekend.light_presses_per_day} presses/weekend day, {timer_wakes} timer wakes/day from firmware, "
        "zero notifications and lock cycles).",
        f"  Away days out of {YEAR_PROFILE_DAYS} model days/year ({YEAR_PROFILE_MONTHS} x "
        f"{SELF_DISCHARGE_MONTH_DAYS}-day months) consume timer wakes only "
        "(no light presses, no notifications, no lock cycles; sleep, divider and self-discharge continue), "
        "spread evenly across the year.",
        "  Uses the report's sleep, divider, self-discharge and seasonal derating assumptions "
        "(seasons repeat every 12 months).",
        "  Parentheses show day shifts from 0 away-days/year.",
        "    Away days/year | " + " | ".join(profile.label for profile in profiles),
    ]
    for days in sorted_days:
        cells = []
        for profile, base_days in zip(profiles, baseline):
            drains = _year_profile_daily_drains(profile, weekday, weekend, away_scenario, days, constants)
            current = (
                base_days if days == 0
                else _year_profile_transition_days(
                    profile, *drains, seasons, derating_by_profile[profile.key], constants,
                )
            )
            cells.append(_format_day_shift(current, base_days))
        lines.append(f"    {_fmt_num(days)} | " + " | ".join(cells))
    return "\n".join(lines)


def _format_storage_period(profiles, storage_months, divider_ma):
    labels = [
        f"{profile.label} ({_fmt_num(profile.self_discharge_pct_per_month)}%/month)"
        for profile in profiles
    ]
    lines = [
        "Storage period (starting percentages at installation, estimates from assumptions)",
        f"  Starts at full nominal capacity. Months are {SELF_DISCHARGE_MONTH_DAYS} days each.",
        f"  Storage uses only self-discharge and divider standing drain ({_fmt_estimated_drain(divider_ma)} mA).",
        "    Storage months | " + " | ".join(labels),
    ]
    for months in sorted(set(storage_months)):
        percentages = [
            f"{percent_from_consumed_mah(profile, _storage_consumed_mah(profile, months, divider_ma)):.2f}%"
            for profile in profiles
        ]
        lines.append(f"    {_fmt_num(months)} | " + " | ".join(percentages))
    return "\n".join(lines)


def _format_starting_charge(constants, profiles, sleep_ma, divider_drain_ma, start_charge_pcts):
    _, _, moderate, _ = _usage_pattern_scenarios(constants, sleep_ma, divider_drain_ma)
    timer_wakes = _fmt_num(moderate.timer_wakes_per_day)
    baseline = [simulate_lifecycle(profile, moderate, constants) for profile in profiles]
    lines = [
        "Starting charge at installation (estimates only, from existing assumptions and placeholder event costs) "
        "— Low / Replace (days)",
        f"  Moderate use: {moderate.light_presses_per_day} light presses/day, "
        f"{timer_wakes} timer wakes/day from firmware, zero notifications and zero lock cycles.",
        "  Uses the report's sleep and divider inputs and both profiles' configured "
        "self-discharge at nominal capacity (20–25 °C).",
        "  Starting charge offsets counted consumption at installation.",
        "  Day 0 means the estimator reports that level or a more severe level at installation.",
        "  Parentheses show day shifts from 100% starting charge.",
        "    Starting charge (%) | " + " | ".join(profile.label for profile in profiles),
    ]
    for pct in sorted({Decimal(100), *start_charge_pcts}, reverse=True):
        cells = [
            _format_transition_shift(
                nominal if pct == 100
                else simulate_lifecycle(profile, moderate, constants, start_charge_pct=pct),
                nominal,
            )
            for profile, nominal in zip(profiles, baseline)
        ]
        lines.append(f"    {_fmt_num(pct)}% | " + " | ".join(cells))
    return "\n".join(lines)


def _format_held_button_drain(constants, profiles, sleep_ma, divider_drain_ma):
    _, _, moderate, _ = _usage_pattern_scenarios(constants, sleep_ma, divider_drain_ma)
    timer_wakes = _fmt_num(moderate.timer_wakes_per_day)
    light_cost = constants.mah_per_light_push
    lines = [
        "Held-button drain (what-if for documented limitation #117) — Low / Replace (days)",
        "  A light button held HIGH can repeatedly wake the board and alternate rocker presses (firmware/README.md).",
        f"  Each assumed extra wake cycle incurs the placeholder light-press cost ({_fmt_num(light_cost)} mAh).",
        f"  Baseline: {moderate.light_presses_per_day} light presses/day, {timer_wakes} timer wakes/day from firmware, "
        "zero notifications and zero lock cycles.",
        "  Uses the report's sleep and divider inputs and both profiles' configured "
        "self-discharge at nominal capacity (20–25 °C).",
        "    Extra light-press wake cycles/day | Extra drain (mAh/day) | "
        + " | ".join(profile.label for profile in profiles),
    ]
    for extra_cycles in (0, 10, 60):
        scenario = replace(moderate, light_presses_per_day=moderate.light_presses_per_day + extra_cycles)
        days = [_format_transition_days(simulate_lifecycle(profile, scenario, constants)) for profile in profiles]
        lines.append(f"    {extra_cycles} | {_fmt_num(extra_cycles * light_cost)} | " + " | ".join(days))
    return "\n".join(lines)


def _format_notification_cadence(constants, profiles, sleep_ma, divider_drain_ma):
    _, _, moderate, _ = _usage_pattern_scenarios(constants, sleep_ma, divider_drain_ma)
    timer_wakes = _fmt_num(moderate.timer_wakes_per_day)
    notify_cost = constants.mah_per_notify
    baseline = [simulate_lifecycle(profile, moderate, constants) for profile in profiles]
    lines = [
        "Notification cadence (estimates only, based on placeholder event costs) — Low / Replace (days)",
        f"  Each assumed attempt adds {_fmt_num(notify_cost)} mAh from the placeholder notification cost, "
        "starting on the day the estimator reaches Low.",
        f"  Moderate use: {moderate.light_presses_per_day} light presses/day, "
        f"{timer_wakes} timer wakes/day from firmware and zero lock cycles.",
        "  Uses the report's sleep and divider inputs and both profiles' configured "
        "self-discharge at nominal capacity (20–25 °C).",
        "  Parentheses show the day shifts from zero attempts/day.",
        "    Assumed attempts/day | Added drain once Low/Replace (mAh/day) | "
        + " | ".join(profile.label for profile in profiles),
    ]
    for attempts in map(Decimal, (0, 1, 4, 24)):
        scenario = replace(moderate, notifications_per_day=attempts)
        days = [
            _format_transition_shift(simulate_lifecycle(profile, scenario, constants), nominal)
            for profile, nominal in zip(profiles, baseline)
        ]
        lines.append(f"    {attempts} | {_fmt_num(attempts * notify_cost)} | " + " | ".join(days))
    return "\n".join(lines)


def _format_spread_margin(nominal_day, adverse_day):
    if nominal_day is None or adverse_day is None:
        return "n/a"
    days = nominal_day - adverse_day
    months = days / SELF_DISCHARGE_MONTH_DAYS
    return f"{months:+.2f} months ({days:+d} days)"


def _format_combined_spread(results_by_scenario, constants, profiles, divider_ma):
    high_sleep = max(SLEEP_SENSITIVITY_MA)
    low_sleep = min(SLEEP_SENSITIVITY_MA)
    winter, summer = DERATING_TEMPERATURES_C
    lines = [
        "Combined adverse/favourable spread (estimates only) — Low / Replace (days)",
        "  Assumptions from the U4 sleep-current grid and docs/POWER_BUDGET.md:",
        f"  Adverse uses {high_sleep} mA board sleep plus {_fmt_estimated_drain(divider_ma)} mA estimated divider drain, "
        f"example self-discharge and winter derating ({winter} °C).",
        "  Nominal uses the main report's sleep, divider and self-discharge inputs at 20–25 °C.",
        f"  Favourable uses {low_sleep} mA total sleep with no separate divider component, "
        f"self-discharge off and summer derating ({summer} °C).",
    ]
    for profile in profiles:
        monthly = EXAMPLE_SELF_DISCHARGE_PCT_PER_MONTH[profile.key]
        cold, warm = EXAMPLE_TEMPERATURE_DERATING_PCT[profile.key]
        lines.append(f"  {profile.label} assumptions: adverse {monthly}%/month and {cold}% derating, "
                     f"favourable 0%/month and {warm}% derating.")

    lines.append("    Scenario | Profile | Adverse | Nominal | Favourable")
    margins = [
        "",
        "Nominal-to-adverse margin (estimates only, using the spread assumptions above)",
        f"  Nominal days minus adverse days, at {SELF_DISCHARGE_MONTH_DAYS} days per month. "
        "A margin is n/a when either estimate is unbounded.",
        "    Scenario | Profile | Low margin | Replace margin",
    ]
    for scenario, results in results_by_scenario:
        adverse_scenario = replace(scenario, sleep_ma=high_sleep, divider_drain_ma=divider_ma)
        favourable_scenario = replace(scenario, sleep_ma=low_sleep, divider_drain_ma=Decimal(0))
        for nominal in results:
            profile = nominal.profile
            monthly = EXAMPLE_SELF_DISCHARGE_PCT_PER_MONTH[profile.key]
            cold, warm = EXAMPLE_TEMPERATURE_DERATING_PCT[profile.key]
            adverse = simulate_lifecycle(
                replace(profile, self_discharge_pct_per_month=monthly), adverse_scenario,
                constants, temperature_derating_pct=cold,
            )
            favourable = simulate_lifecycle(
                replace(profile, self_discharge_pct_per_month=Decimal(0)), favourable_scenario,
                constants, temperature_derating_pct=warm,
            )
            days = [_format_transition_days(result) for result in (adverse, nominal, favourable)]
            lines.append("    " + " | ".join([scenario.name, profile.label, *days]))
            low_margin = _format_spread_margin(nominal.days_to_low, adverse.days_to_low)
            replace_margin = _format_spread_margin(nominal.days_to_replace, adverse.days_to_replace)
            margins.append("    " + " | ".join((scenario.name, profile.label, low_margin, replace_margin)))
    return "\n".join(lines + margins)


def format_report(results_by_scenario, constants, profiles, sleep_ma, divider_drain_ma=Decimal(0),
                  *, derating_by_profile=None, divider_resistors=DIVIDER_DESIGN_RESISTORS):
    show_temperature = derating_by_profile and any(any(rates) for rates in derating_by_profile.values())
    lines = [
        "Battery lifecycle simulation (ESTIMATES ONLY — based on placeholder event costs; not measured lifetime).",
        "Uses existing firmware/battery_estimator.h profiles and firmware/door_lock.ino constants as-is.",
        f"Profiles: {', '.join(f'{p.label} ({_fmt_num(p.capacity_mah)} mAh, {p.cells} cells)' for p in profiles)}.",
        (
            f"Placeholder event costs (firmware/door_lock.ino, docs/POWER_BUDGET.md): "
            f"light press {_fmt_num(constants.mah_per_light_push)} mAh, "
            f"timer wake {_fmt_num(constants.mah_per_timer_wake)} mAh, "
            f"WiFi notify (Low/Replace only) {_fmt_num(constants.mah_per_notify)} mAh, "
            f"lock cycle (on hold) {_fmt_num(constants.mah_per_lock_cycle)} mAh."
        ),
        (
            f"Level thresholds: OK >= {_fmt_num(constants.level_ok_min)}%, "
            f"Low >= {_fmt_num(constants.level_low_min)}%, "
            f"Replace < {_fmt_num(constants.level_low_min)}%."
        ),
    ]
    if divider_drain_ma > 0:
        lines.append(
            f"Board sleep input: {_fmt_num(sleep_ma)} mA ({_fmt_num(_standing_daily_mah(sleep_ma))} mAh/day)."
        )
    elif sleep_ma > 0:
        lines.append(
            f"Standing sleep drain: {_fmt_num(sleep_ma)} mA ({_fmt_num(_standing_daily_mah(sleep_ma))} mAh/day) included."
        )
    else:
        lines.append(
            "Standing sleep drain: 0 mA (excluded; pass --sleep-ma to include measured U4 deep-sleep current, "
            "e.g. 0.2 mA U4 pass line)."
        )
    if divider_drain_ma > 0:
        lines.append(
            f"Divider standing drain component: {_fmt_estimated_drain(divider_drain_ma)} mA "
            f"({_fmt_estimated_drain(_standing_daily_mah(divider_drain_ma))} mAh/day) included separately "
            "(analysis estimate)."
        )
    lines.append(
        "Self-discharge assumptions (analysis inputs, not measured pack losses): CLI rates default to 0; "
        f"constant daily loss = nominal pack capacity × monthly percentage / 100 / {SELF_DISCHARGE_MONTH_DAYS}. "
        "See docs/POWER_BUDGET.md for example rates and their basis."
    )
    for profile in profiles:
        daily_mah = _self_discharge_daily_mah(profile)
        lines.append(
            f"  {profile.label}: {_fmt_num(profile.self_discharge_pct_per_month)}%/month "
            f"({_fmt_estimated_drain(daily_mah)} mAh/day)"
        )
    if show_temperature:
        lines.append(
            "Temperature derating assumptions (analysis inputs, not measurements): "
            "percentage reduction in usable capacity from nominal (20–25 °C)."
        )
        for profile in profiles:
            rates = derating_by_profile[profile.key]
            assumptions = ", ".join(f"{_fmt_num(rate)}% at {temperature} °C"
                                    for temperature, rate in zip(DERATING_TEMPERATURES_C, rates))
            lines.append(f"  {profile.label}: {assumptions}")
    excluded_effects = ("voltage sag and cutoff derating" if show_temperature
                        else "voltage sag, temperature effects and cutoff derating")
    lines.append(
        "Model note: replays coulomb-count consumption through the mirrored estimator (non-limiting rest voltage, "
        f"under-load check skipped); notifications apply only once Low/Replace is reached; excludes {excluded_effects}."
    )
    if show_temperature:
        lines.append(
            "Nominal results and U4 sleep-current sensitivity use nominal capacity. "
            "Temperature sensitivity scales usable capacity only, with the daily drain in each phase held fixed."
        )

    profile_specific_drain = any(p.self_discharge_pct_per_month for p in profiles)
    format_daily_mah = (_fmt_estimated_drain if (profile_specific_drain or divider_drain_ma > 0)
                        else _fmt_num)
    for scenario, results in results_by_scenario:
        parts = [
            f"light {_fmt_num(scenario.light_presses_per_day)}/day",
            f"timer {_fmt_num(scenario.timer_wakes_per_day)}/day",
            f"notify {_fmt_num(scenario.notifications_per_day)}/day on Low/Replace",
        ]
        if scenario.lock_cycles_per_day > 0:
            parts.append(f"lock {_fmt_num(scenario.lock_cycles_per_day)}/day")
        if scenario.sleep_ma > 0:
            sleep_label = "board sleep" if scenario.divider_drain_ma > 0 else "sleep"
            parts.append(f"{sleep_label} {_fmt_num(scenario.sleep_ma)} mA")
        lines.append("")
        lines.append(f"Scenario: {scenario.name} ({', '.join(parts)})")
        for res in results if profile_specific_drain else results[:1]:
            label = f"{res.profile.label} " if profile_specific_drain else ""
            lines.append(
                f"  {label}daily drain (placeholder estimate): OK phase {format_daily_mah(res.ok_daily_mah)} mAh/day, "
                f"Low phase {format_daily_mah(res.low_daily_mah)} mAh/day"
            )
        for res in results:
            if res.days_to_low is None:
                lines.append(
                    f"  {res.profile.label} ({_fmt_num(res.profile.capacity_mah)} mAh): "
                    f"Low unbounded, Replace unbounded"
                )
            else:
                window = res.days_to_replace - res.days_to_low
                lines.append(
                    f"  {res.profile.label} ({_fmt_num(res.profile.capacity_mah)} mAh): "
                    f"Low day {res.days_to_low}, Replace day {res.days_to_replace} "
                    f"(Low->Replace {window} days)"
                )
        lines.extend(_format_sleep_sensitivity(scenario, constants, profiles, divider_resistors))
        if show_temperature:
            lines.extend(_format_temperature_sensitivity(scenario, results, constants, derating_by_profile))

    lines.append("")
    lines.append(
        "Descriptive estimate only (placeholder event costs); measure real deep-sleep current (U4), "
        "light-press charge (U6), and pack discharge on hardware before treating as expected service life."
    )
    return "\n".join(lines)


def _nonnegative_decimal(text, opt_name, parser, maximum=MAX_CLI_VALUE, *, inclusive=True, positive=False):
    try:
        value = Decimal(text)
        if (not value.is_finite() or value < 0 or (positive and value == 0)
                or value > maximum or (value == maximum and not inclusive)):
            raise ValueError
    except (DecimalException, ValueError):
        upper_bound = "<=" if inclusive else "<"
        lower_bound = ">" if positive else ">="
        parser.exit(2, f"INVALID: {opt_name} {text!r} (need a finite value {lower_bound} 0 "
                       f"and {upper_bound} {maximum})\n")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--profile", choices=("all", "alkaline", "nimh"), default="all",
                        help="battery profile to simulate (default: all)")
    parser.add_argument("--sleep-ma",
                        help="constant deep-sleep current in mA (default: 0); use the total sleep current, "
                             "or the board-only current when adding a separate divider component")
    parser.add_argument("--divider-drain", action="store_true",
                        help="add the estimated divider standing drain as a separate analysis component (default: excluded)")
    parser.add_argument("--divider-drain-ma", default=None,
                        help="optional divider standing drain analysis input in mA (>= 0; 0 disables; "
                             "overrides --divider-drain)")
    parser.add_argument("--divider-top-ohm", metavar="OHM",
                        help="top divider resistor in ohms; supply with --divider-bottom-ohm (default: 120000)")
    parser.add_argument("--divider-bottom-ohm", metavar="OHM",
                        help="bottom divider resistor in ohms; supply with --divider-top-ohm (default: 100000)")
    parser.add_argument("--divider-ratio-error-pct", action="append", default=[], metavar="PCT",
                        help="assumed percent error in the actual divider ratio relative to 2.20 "
                             "(default: 0); repeat to compare multiple errors against zero")
    parser.add_argument("--load-collapse-threshold-v", action="append", default=[], metavar="V",
                        help="load-collapse threshold assumption in volts per cell; repeat to compare "
                             "values against the firmware default for both profiles")
    parser.add_argument("--timer-wake-duration-s", action="append", default=[], metavar="S",
                        help="assumed active timer wake duration in seconds (>= 0, <= 86400); "
                             "repeat to compare durations against the placeholder timer event cost")
    for key in ("alkaline", "nimh"):
        parser.add_argument(f"--{key}-self-discharge-pct-per-month", default="0",
                            help=f"{key} self-discharge assumption in %% of nominal capacity per 30 days (default: 0)")
        for temperature in DERATING_TEMPERATURES_C:
            parser.add_argument(f"--derating-{key}-pct-at-{temperature}c", default="0", metavar="PCT",
                                help=f"{key} assumed capacity loss at {temperature} °C vs. 20–25 °C "
                                     "(percent, >= 0 and < 100, default: 0)")
    parser.add_argument("--light-presses", default=None,
                        help="custom scenario: light presses per day (>= 0)")
    parser.add_argument("--timer-wakes", default=None,
                        help="custom scenario: timer wakes per day (>= 0; default from firmware)")
    parser.add_argument("--notifications", default=None,
                        help="custom scenario: WiFi notifications per day once Low/Replace (>= 0; default 0)")
    parser.add_argument("--lock-cycles", default=None,
                        help="custom scenario: lock cycles per day (>= 0; default 0, lock on hold)")
    parser.add_argument("--combined-spread", action="store_true",
                        help="append adverse, nominal and favourable estimates using documented assumptions")
    parser.add_argument("--usage-patterns", action="store_true",
                        help="append estimates for built-in usage patterns at nominal capacity")
    parser.add_argument("--profile-compare", action="store_true",
                        help="append side-by-side estimates and a light-press crossover summary for both profiles "
                             "at the report's usage, sleep and temperature inputs")
    parser.add_argument("--compare-sleep-ma", action="append", default=[], metavar="MA",
                        help="stated sleep current in mA (>= 0, repeatable) to also compare both profiles "
                             "under --profile-compare; omitting or matching only the report's sleep current "
                             "keeps the default comparison output unchanged")
    # Preserve the prefix accepted before --compare-start-charge-pct was added.
    parser.add_argument("--compare-s", dest="compare_sleep_ma", action="append",
                        default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    parser.add_argument("--compare-temperature", choices=("nominal", "winter", "summer"),
                        action="append", default=[], metavar="TEMP",
                        help="stated temperature regime (nominal, winter, summer; repeatable) to compare "
                             "both profiles under --profile-compare using the configured temperature derating "
                             "inputs; omitting or selecting all three keeps the default comparison output unchanged")
    # Preserve the prefix accepted before --compare-timer-wake-duration-s was added.
    parser.add_argument("--compare-t", dest="compare_temperature",
                        choices=("nominal", "winter", "summer"),
                        action="append", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    parser.add_argument("--compare-usage-pattern", choices=("idle", "light", "moderate", "heavy"),
                        action="append", default=[], metavar="PATTERN",
                        help="stated built-in usage pattern (idle, light, moderate, heavy; repeatable) to compare "
                             "both profiles under --profile-compare using the --usage-patterns inputs; "
                             "omitting keeps the default comparison output unchanged")
    parser.add_argument("--compare-start-charge-pct", action="append", default=[], metavar="PCT",
                        help="assumed starting battery charge percentage at installation (0–100, repeatable) "
                             "to also compare both profiles under --profile-compare; omitting or stating only 100 "
                             "keeps the default comparison output unchanged")
    # Preserve the prefix accepted before --compare-storage-months was added.
    parser.add_argument("--compare-st", dest="compare_start_charge_pct", action="append",
                        default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    parser.add_argument("--compare-divider-drain", action="store_true",
                        help="also compare both profiles under --profile-compare with the resistor-based "
                             "estimated divider standing drain component; matching only the report's divider drain "
                             "keeps the default comparison output unchanged")
    parser.add_argument("--compare-divider-drain-ma", action="append", default=[], metavar="MA",
                        help="stated divider standing drain component in mA (>= 0, repeatable) to also compare "
                             "both profiles under --profile-compare; omitting or matching only the report's divider "
                             "drain keeps the default comparison output unchanged")
    parser.add_argument("--compare-notification-cadence", action="append", default=[], metavar="ATTEMPTS",
                        help="assumed notification attempts per day once Low/Replace (>= 0, e.g. 0, 1, 4, 24; "
                             "repeatable) to also compare both profiles under --profile-compare; omitting or "
                             "matching every compared scenario's notification rate keeps the default comparison "
                             "output unchanged")
    parser.add_argument("--compare-held-button-drain", action="append", default=[], metavar="CYCLES",
                        help="assumed extra light-press wake cycles per day from a held button "
                             "(limitation #117; >= 0, e.g. 0, 10, 60; repeatable) to also compare both profiles "
                             "under --profile-compare; omitting or stating only 0 keeps the default comparison "
                             "output unchanged")
    parser.add_argument("--compare-storage-months", action="append", default=[], metavar="MONTHS",
                        help="assumed storage duration before installation in 30-day months (>= 0, e.g. 0, 3, 6, 12; "
                             "repeatable) to also compare both profiles under --profile-compare using the "
                             "configured self-discharge rates and storage divider drain; omitting or stating only 0 "
                             "keeps the default comparison output unchanged")
    parser.add_argument("--compare-timer-wake-duration-s", action="append", default=[], metavar="S",
                        help="assumed active timer wake duration in seconds (>= 0, <= 86400, e.g. 1, 5, 10, 20; "
                             "repeatable) to also compare both profiles under --profile-compare by scaling the "
                             "placeholder timer wake cost from the 10 s baseline; omitting or stating only 10 "
                             "keeps the default comparison output unchanged")
    parser.add_argument("--compare-load-collapse-threshold-v", action="append", default=[], metavar="V",
                        help="assumed load-collapse threshold in volts per cell (>= 0; repeatable) to also "
                             "compare both profiles under --profile-compare, reusing the load-collapse "
                             "threshold assumption; omitting keeps the default comparison output unchanged")
    parser.add_argument("--compare-divider-top-ohm", action="append", default=[], metavar="OHM",
                        help="stated top divider resistor in ohms (> 0; repeatable) to also compare both "
                             "profiles under --profile-compare; pairs positionally with "
                             "--compare-divider-bottom-ohm; omitting (or stating only the nominal pair) keeps "
                             "the default comparison output unchanged")
    parser.add_argument("--compare-divider-bottom-ohm", action="append", default=[], metavar="OHM",
                        help="stated bottom divider resistor in ohms (> 0; repeatable); see "
                             "--compare-divider-top-ohm")
    parser.add_argument("--weekly-rhythm", action="store_true",
                        help="append weekday/weekend usage estimates for both profiles "
                             "(with temperature derating when configured)")
    parser.add_argument("--year-profile", action="store_true",
                        help="append month-end estimates and first Low/Replace months for both profiles")
    parser.add_argument("--storage-months", action="append", default=[], metavar="MONTHS",
                        help="estimate starting percentages after storage (>= 0; repeat to compare durations; "
                             "zero alone keeps the usual report)")
    parser.add_argument("--start-charge-pct", action="append", default=[], metavar="PCT",
                        help="assumed starting battery charge percentage at installation (0–100, repeatable; "
                             "compares moderate-use Low/Replace timing for both profiles; "
                             "100 alone keeps the usual report)")
    parser.add_argument("--year-rhythm", choices=("flat", "weekend-heavy", "same-total"), default="flat",
                        help="existing weekly rhythm to use in --year-profile (default: flat moderate)")
    months = range(1, YEAR_PROFILE_MONTHS + 1)
    parser.add_argument("--winter-month", type=int, choices=months, action="append", default=[], metavar="MONTH",
                        help="apply the 0 °C assumption in this year-profile month (1–12, repeatable)")
    parser.add_argument("--summer-month", type=int, choices=months, action="append", default=[], metavar="MONTH",
                        help="apply the 40 °C assumption in this year-profile month (1–12, repeatable)")
    parser.add_argument("--away-month", type=int, choices=months, action="append", default=[], metavar="MONTH",
                        help="apply the holiday away pattern (timer wakes only, no presses) "
                             "in this year-profile month (1–12, repeatable)")
    parser.add_argument("--away-days", action="append", default=[], metavar="DAYS",
                        help="assumed holiday away days per 360-day year for the year profile "
                             "(0–360, repeatable; timer wakes only, zero alone keeps the usual report)")
    parser.add_argument("--held-button-drain", action="store_true",
                        help="append held-button drain what-if estimates for both profiles (limitation #117)")
    parser.add_argument("--notification-cadence", action="store_true",
                        help="append notification attempts/day drain and lifecycle estimates for both profiles")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent,
                        help="repository root containing firmware/ sources")
    args = parser.parse_args(argv)
    if set(args.winter_month).intersection(args.summer_month):
        parser.error("a year-profile month cannot be both winter and summer")

    ratio_errors = []
    for raw in args.divider_ratio_error_pct:
        try:
            ratio_errors.append(_divider_ratio_error(raw))
        except (DecimalException, ValueError) as error:
            parser.exit(2, f"INVALID: --divider-ratio-error-pct {raw!r} ({error})\n")
    divider_resistors = DIVIDER_DESIGN_RESISTORS
    if (args.divider_top_ohm is None) != (args.divider_bottom_ohm is None):
        parser.error("--divider-top-ohm and --divider-bottom-ohm must be supplied together")
    if args.divider_top_ohm is not None:
        stated_resistors = (
            _nonnegative_decimal(args.divider_top_ohm, "--divider-top-ohm", parser, positive=True),
            _nonnegative_decimal(args.divider_bottom_ohm, "--divider-bottom-ohm", parser, positive=True),
        )
        if stated_resistors != DIVIDER_DESIGN_RESISTORS:
            divider_resistors = stated_resistors
    try:
        estimated_divider_ma = divider_standing_drain_ma(*divider_resistors)
        if estimated_divider_ma > MAX_CLI_VALUE:
            raise ValueError(f"need a standing drain <= {MAX_CLI_VALUE} mA")
        _, resistor_error = _divider_ratio_and_error(*divider_resistors)
        resistor_error = _divider_ratio_error(resistor_error)
    except (DecimalException, ValueError) as error:
        parser.exit(2, f"INVALID: --divider-top-ohm/--divider-bottom-ohm ({error})\n")
    collapse_thresholds = [
        _nonnegative_decimal(raw, "--load-collapse-threshold-v", parser)
        for raw in args.load_collapse_threshold_v
    ]
    timer_wake_durations = [
        _nonnegative_decimal(raw, "--timer-wake-duration-s", parser, maximum=MAX_TIMER_WAKE_DURATION_S)
        for raw in args.timer_wake_duration_s
    ]
    storage_months = [_nonnegative_decimal(raw, "--storage-months", parser) for raw in args.storage_months]
    start_charge_pcts = [
        _nonnegative_decimal(raw, "--start-charge-pct", parser, maximum=100)
        for raw in args.start_charge_pct
    ]
    away_days = [
        _nonnegative_decimal(raw, "--away-days", parser, maximum=YEAR_PROFILE_DAYS)
        for raw in args.away_days
    ]
    compare_sleep_currents = [
        _nonnegative_decimal(raw, "--compare-sleep-ma", parser)
        for raw in args.compare_sleep_ma
    ]
    compare_start_charge_pcts = [
        _nonnegative_decimal(raw, "--compare-start-charge-pct", parser, maximum=100)
        for raw in args.compare_start_charge_pct
    ]
    compare_divider_drains = [
        _nonnegative_decimal(raw, "--compare-divider-drain-ma", parser)
        for raw in args.compare_divider_drain_ma
    ]
    if args.compare_divider_drain:
        compare_divider_drains.append(estimated_divider_ma)
    compare_notification_cadences = [
        _nonnegative_decimal(raw, "--compare-notification-cadence", parser)
        for raw in args.compare_notification_cadence
    ]
    compare_held_button_cycles = [
        _nonnegative_decimal(raw, "--compare-held-button-drain", parser)
        for raw in args.compare_held_button_drain
    ]
    compare_storage_months = [
        _nonnegative_decimal(raw, "--compare-storage-months", parser)
        for raw in args.compare_storage_months
    ]
    compare_timer_wake_durations = [
        _nonnegative_decimal(raw, "--compare-timer-wake-duration-s", parser, maximum=MAX_TIMER_WAKE_DURATION_S)
        for raw in args.compare_timer_wake_duration_s
    ]

    compare_load_collapse_thresholds = [
        _nonnegative_decimal(raw, "--compare-load-collapse-threshold-v", parser)
        for raw in args.compare_load_collapse_threshold_v
    ]

    if len(args.compare_divider_top_ohm) != len(args.compare_divider_bottom_ohm):
        parser.error("--compare-divider-top-ohm and --compare-divider-bottom-ohm must be supplied in equal numbers")
    compare_divider_resistors = []
    for top_raw, bottom_raw in zip(args.compare_divider_top_ohm, args.compare_divider_bottom_ohm):
        pair = (
            _nonnegative_decimal(top_raw, "--compare-divider-top-ohm", parser, positive=True),
            _nonnegative_decimal(bottom_raw, "--compare-divider-bottom-ohm", parser, positive=True),
        )
        try:
            if divider_standing_drain_ma(*pair) > MAX_CLI_VALUE:
                raise ValueError(f"need a standing drain <= {MAX_CLI_VALUE} mA")
            _divider_ratio_error(_divider_ratio_and_error(*pair)[1])
        except (DecimalException, ValueError) as error:
            parser.exit(2, f"INVALID: --compare-divider-top-ohm/--compare-divider-bottom-ohm ({error})\n")
        compare_divider_resistors.append(pair)

    custom_sleep_ma = None
    if args.sleep_ma is not None:
        custom_sleep_ma = _nonnegative_decimal(args.sleep_ma, "--sleep-ma", parser)
    sleep_ma = Decimal(0) if custom_sleep_ma is None else custom_sleep_ma
    custom_flags = (args.light_presses, args.timer_wakes, args.notifications, args.lock_cycles)
    custom_mode = any(flag is not None for flag in custom_flags)

    try:
        constants = load_constants(args.root)
    except (OSError, ValueError) as error:
        parser.exit(2, f"INVALID: {error}\n")

    if args.divider_drain_ma is not None:
        divider_drain_ma = _nonnegative_decimal(args.divider_drain_ma, "--divider-drain-ma", parser)
    elif args.divider_drain:
        divider_drain_ma = estimated_divider_ma
    else:
        divider_drain_ma = Decimal(0)

    if custom_mode:
        light = _nonnegative_decimal(args.light_presses, "--light-presses", parser) if args.light_presses is not None else Decimal(0)
        timer = (_nonnegative_decimal(args.timer_wakes, "--timer-wakes", parser)
                 if args.timer_wakes is not None else constants.default_timer_wakes_per_day)
        notify = _nonnegative_decimal(args.notifications, "--notifications", parser) if args.notifications is not None else Decimal(0)
        locks = _nonnegative_decimal(args.lock_cycles, "--lock-cycles", parser) if args.lock_cycles is not None else Decimal(0)
        scenarios = (Scenario("Custom scenario", light, timer, notify, lock_cycles_per_day=locks,
                              sleep_ma=sleep_ma, divider_drain_ma=divider_drain_ma),)
    else:
        scenarios = default_scenarios(constants, sleep_ma=sleep_ma, divider_drain_ma=divider_drain_ma)

    configured_profiles = []
    derating_by_profile = {}
    for profile in (constants.alkaline, constants.nimh):
        opt_name = f"{profile.key}-self-discharge-pct-per-month"
        rate = _nonnegative_decimal(getattr(args, opt_name.replace("-", "_")),
                                    f"--{opt_name}", parser, maximum=MAX_SELF_DISCHARGE_PCT)
        derating_rates = []
        for temperature in DERATING_TEMPERATURES_C:
            opt_name = f"derating-{profile.key}-pct-at-{temperature}c"
            derating_rates.append(_nonnegative_decimal(getattr(args, opt_name.replace("-", "_")),
                                                       f"--{opt_name}", parser, maximum=100, inclusive=False))
        configured_profiles.append(replace(profile, self_discharge_pct_per_month=rate))
        derating_by_profile[profile.key] = tuple(derating_rates)
    profiles = tuple(profile for profile in configured_profiles if args.profile in ("all", profile.key))

    results_by_scenario = [
        (scenario, tuple(simulate_lifecycle(profile, scenario, constants) for profile in profiles))
        for scenario in scenarios
    ]
    print(format_report(results_by_scenario, constants, profiles, sleep_ma,
                        divider_drain_ma=divider_drain_ma,
                        divider_resistors=divider_resistors,
                        derating_by_profile={profile.key: derating_by_profile[profile.key] for profile in profiles}))
    if args.combined_spread:
        print("\n" + _format_combined_spread(results_by_scenario, constants, profiles, estimated_divider_ma))
    if args.usage_patterns:
        print("\n" + _format_usage_patterns(constants, profiles, sleep_ma, divider_drain_ma))
    storage_divider_ma = estimated_divider_ma if args.divider_drain_ma is None else divider_drain_ma
    if args.profile_compare:
        print("\n" + _format_profile_comparison(
            scenarios, constants, configured_profiles, derating_by_profile,
            compare_sleep_ma=compare_sleep_currents,
            compare_temperatures=args.compare_temperature,
            compare_usage_patterns=args.compare_usage_pattern,
            compare_start_charge_pcts=compare_start_charge_pcts,
            compare_divider_drain_ma=compare_divider_drains,
            compare_notification_cadences=compare_notification_cadences,
            compare_held_button_cycles=compare_held_button_cycles,
            compare_storage_months=compare_storage_months,
            storage_divider_ma=storage_divider_ma,
            compare_timer_wake_duration_s=compare_timer_wake_durations,
            compare_load_collapse_threshold_v=compare_load_collapse_thresholds,
            compare_divider_resistors=compare_divider_resistors,
        ))
    if args.weekly_rhythm:
        print("\n" + _format_weekly_rhythm(
            constants, configured_profiles, sleep_ma, divider_drain_ma,
            derating_by_profile=derating_by_profile,
        ))
    if args.year_profile or any(away_days):
        seasons_by_month = {
            month: temperature
            for temperature, season_months in zip(DERATING_TEMPERATURES_C, (args.winter_month, args.summer_month))
            for month in season_months
        }
        year_seasons = [seasons_by_month.get(month) for month in months]
        rhythm = _weekly_rhythms(constants, sleep_ma, divider_drain_ma)[args.year_rhythm]
        if args.year_profile:
            print("\n" + _format_year_profile(
                constants, configured_profiles, rhythm, year_seasons, derating_by_profile,
                away_months=args.away_month,
            ))
        if any(away_days):
            print("\n" + _format_year_away_period(
                constants, configured_profiles, rhythm, year_seasons, derating_by_profile, away_days,
            ))
    if args.held_button_drain:
        print("\n" + _format_held_button_drain(constants, configured_profiles, sleep_ma, divider_drain_ma))
    if args.notification_cadence:
        print("\n" + _format_notification_cadence(constants, configured_profiles, sleep_ma, divider_drain_ma))
    if resistor_error or any(ratio_errors):
        print("\n" + _format_divider_ratio_sensitivity(
            results_by_scenario, constants, profiles, [*ratio_errors, resistor_error],
            resistor_error=resistor_error,
        ))
    if any(value != constants.load_cell_min_v for value in collapse_thresholds):
        print("\n" + _format_load_collapse_sensitivity(scenarios, constants, configured_profiles, collapse_thresholds))
    if timer_wake_durations:
        print("\n" + _format_timer_wake_duration_sensitivity(
            results_by_scenario, constants, custom_sleep_ma, divider_drain_ma, timer_wake_durations,
        ))
    if any(storage_months):
        print("\n" + _format_storage_period(configured_profiles, storage_months, storage_divider_ma))
    if any(pct != 100 for pct in start_charge_pcts):
        print("\n" + _format_starting_charge(
            constants, configured_profiles, sleep_ma, divider_drain_ma, start_charge_pcts,
        ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
