"""Check explicit GPIO / light / timer claims in the CURRENT docs against the firmware.

  python3 tools/doc_consistency.py [--root DIR]

Firmware (firmware/door_lock.ino, tools/light_servo_bench/light_servo_bench.ino)
is the source of truth; docs are never trusted over it. Dependency-free.
Exit 0: no mismatch. Exit 1: mismatch (file:line reported). Exit 2: setup error
(missing source/doc, constant not parsable, expected claim not found, stale
exclusion). Nothing is edited. Details: firmware/README.md "Doc consistency".

Coverage (explicit phrases only, no prose inference):
  docs: README.md, docs/BENCH_WIRING.md, docs/BENCH_QUICKSTART.md,
        firmware/README.md (pin table and wake table)
  pins: every PIN_* int in the firmware must be registered in PIN_CLAIMS and
        every registered pin must exist in the firmware and be claimed by at
        least one current doc line (else setup error). Claims are the role
        phrases in PIN_CLAIMS plus the pin table rows. Other GPIO<n> mentions are listed
        as "unchecked" and only required to be a real firmware pin.
  consts: LIGHT_SERVO_REST_ANGLE, LIGHT_PRESS_DELTA_DEG, LIGHT_PUSH_HOLD_MS,
        LIGHT_UPPER_PRESS_SIGN, TIMER_WAKEUP_US (hours), bench pressDelta and CYCLE_MS (seconds).
  bench: SERVO_PIN, REST_ANGLE, pressDelta, HOLD_MS, STEP_MS_PER_DEG must
        match their production counterparts in firmware/door_lock.ino.
        An intentional difference declares both the bench and production values.
        CYCLE_MS and TIMER_WAKEUP_US are compared in milliseconds. The checker
        also recognises the bench press guard and the production timer registration.
  svg:  docs/assets/bench-wiring.svg GPIO labels must be pins that
        BENCH_WIRING.md verifiably uses; label-to-role layout is NOT parsed.
Excluded (see EXCLUDED, each must still match or it is reported stale):
  history lines; the temporary 60 s build (tools/bench.sh override, not a
  firmware constant); docs/LIGHT_SWITCH.md, THUMB_TURN_STUDY.md, PLAN.md,
  ASSEMBLY.md, POWER_BUDGET.md, README.ja.md (design studies / other scope).
"""

import argparse
from fractions import Fraction
from pathlib import Path
import re
import sys

FW, BENCH = "firmware/door_lock.ino", "tools/light_servo_bench/light_servo_bench.ino"
DOCS = ("README.md", "docs/BENCH_WIRING.md", "docs/BENCH_QUICKSTART.md", "firmware/README.md")
SVG = "docs/assets/bench-wiring.svg"
EXCLUDED = (("docs/BENCH_QUICKSTART.md", r"used to say GPIO\d+", "history of a fixed ASSEMBLY.md error"),)

# pin constant -> regexes whose group 1 is the GPIO number (table rows: no GPIO prefix).
PIN_CLAIMS = {
    # PIN_LOCK_SERVO: lock work is on hold; only the firmware/README.md pin table row states it.
    "PIN_LOCK_SERVO": (r"^\| (\d+) \| MG946R の信号線",),
    "PIN_LIGHT_SERVO": (r"servo signal to GPIO(\d+)", r"Connect GPIO(\d+) to servo signal", r"^\| (\d+) \| 9 g servo signal",
                        r"^\| (\d+) \| 9G の信号線"),
    # "...pull-up to 3.3 V; GPIO33 and" ends a wrapped line (next line: "GPIO32 have no button pressed").
    "PIN_LIGHT_BUTTON": (r"GPIO(\d+) button", r"button between GPIO(\d+) and", r"pull-up to 3\.3 V; GPIO(\d+) and$",
                         r"^\| (\d+) \| light button", r"^\| (\d+) \| 照明ボタン", r"照明ボタン（GPIO(\d+)）"),
    "PIN_LOCK_BUTTON": (r"^GPIO(\d+) have no button", r"^\| (\d+) \| lock button", r"^\| (\d+) \| 施錠ボタン", r"施錠ボタン（GPIO(\d+)）"),
    "PIN_DOOR_SENSOR": (r"jumper GPIO(\d+) (?:directly|straight)", r"GPIO(\d+) (?:\(door sensor\)|10 kOhm to GND|to GND \(so|stays tied)",
                        r"kΩ from GPIO(\d+) to GND", r"see GPIO(\d+) below", r"^\| (\d+) \| door sensor",
                        r"^\| (\d+) \| リードスイッチ", r"ドアセンサ（GPIO(\d+)、"),
    "PIN_LOCK_STATE": (r"from GPIO(\d+) to ESP32 3\.3 V", r"GPIO(\d+) 10 kOhm to 3\.3 V", r"GPIO(\d+) keeps its", r"^\| (\d+) \| lock-state", r"^\| (\d+) \| 回し切り検出マイクロスイッチ"),
    "PIN_BATTERY_ADC": (r"\(GPIO(\d+) floats\)", r"GPIO(\d+) is left floating", r"GPIO(\d+) battery divider", r"R_TOP from supply\+ to GPIO(\d+)",
                        r"R_BOT from GPIO(\d+) to GND", r"GPIO(\d+) pin \(to GND\)", r"^\| (\d+) \| battery divider",
                        r"^\| (\d+) \| 電池電圧の分圧出力", r"→ GPIO(\d+) → R_BOT"),
    "PIN_SERVO_POWER_EN": (r"GPIO(\d+) FET", r"^\| (\d+) \| servo-power FET", r"^\| (\d+) \| サーボ電源FETのゲート"),
    "PIN_STATUS_LED": (r"^\| (\d+) \| status LED", r"^\| (\d+) \| 状態表示LED"),
}
# (bench constant, firmware constant, declared (bench, production) pair or None)
BENCH_CONSTS = (
    ("SERVO_PIN", "PIN_LIGHT_SERVO", None),
    ("REST_ANGLE", "LIGHT_SERVO_REST_ANGLE", None),
    ("pressDelta", "LIGHT_PRESS_DELTA_DEG", (11, 12)),  # lower U6 tuning start
    ("HOLD_MS", "LIGHT_PUSH_HOLD_MS", None),
    ("STEP_MS_PER_DEG", "LIGHT_SWEEP_STEP_MS", None),
    ("CYCLE_MS", "TIMER_WAKEUP_MS", (4_000, 21_600_000)),  # auto-press vs deep-sleep timer
)
# (label, regex with group 1 = number, firmware value key)
CONST_CLAIMS = (
    ("light rest angle", r"centre \((\d+) deg\)", "LIGHT_SERVO_REST_ANGLE"),
    ("light swing", r"swings about (\d+) deg", "LIGHT_PRESS_DELTA_DEG"),
    ("light swing", r"firmware default (\d+)\)", "LIGHT_PRESS_DELTA_DEG"),
    ("light hold seconds", r"holds about ([\d.]+) s\b", "HOLD_S"),
    ("upper press sign", r"`LIGHT_UPPER_PRESS_SIGN` is ([+-]\d)", "LIGHT_UPPER_PRESS_SIGN"),
    ("timer hours", r"\b(\d+) h timer", "TIMER_H"),
    ("timer hours", r"production \((\d+) h\)", "TIMER_H"),
    ("bench swing", r"bench default is (\d+) deg", "BENCH_DELTA"),
    ("bench cycle seconds", r"presses, alternating A and B, every ([\d.]+) s\b", "BENCH_CYCLE_S"),
)


class Setup(Exception):
    pass


def num(expr):
    """Product of integer literals (with U/L/ULL suffixes) or one signed int; no eval."""
    try:
        out = Fraction(1)
        for part in expr.split("*"):
            out *= int(re.sub(r"[ULul]+$", "", part.strip()).replace("+", ""))
        return out
    except ValueError:
        raise Setup(f"cannot parse constant expression: {expr!r}")


def read(root, rel):
    try:
        return (root / rel).read_text(encoding="utf-8")
    except OSError as e:
        raise Setup(f"{rel}: cannot read ({e.strerror})")


def sketch_code(root, rel):
    return re.sub(r"//[^\n]*|/\*.*?\*/", lambda m: " " + "\n" * m[0].count("\n"),
                  read(root, rel), flags=re.S)


def firmware(root):
    src = sketch_code(root, FW)
    consts = dict(re.findall(r"static const \w+ (\w+)\s*=\s*([^;]+);", src))
    firmware_pins = {n for n in consts if n.startswith("PIN_")}
    unregistered, stale = sorted(firmware_pins - set(PIN_CLAIMS)), sorted(set(PIN_CLAIMS) - firmware_pins)
    if unregistered or stale:
        raise Setup(f"{FW}: PIN_* constants and PIN_CLAIMS differ; no claims registered for: {', '.join(unregistered) or '-'}; "
                    f"registered but not in firmware: {', '.join(stale) or '-'} (update PIN_CLAIMS)")
    vals = {}
    for name in [*PIN_CLAIMS, "LIGHT_SERVO_REST_ANGLE", "LIGHT_PRESS_DELTA_DEG", "LIGHT_PUSH_HOLD_MS", "LIGHT_UPPER_PRESS_SIGN",
                 "LIGHT_SWEEP_STEP_MS", "TIMER_WAKEUP_US"]:
        if name not in consts:
            raise Setup(f"{FW}: constant {name} not found")
        vals[name] = num(consts[name])
    vals["HOLD_S"] = vals["LIGHT_PUSH_HOLD_MS"] / 1000
    vals["TIMER_H"] = vals["TIMER_WAKEUP_US"] / 3_600_000_000
    vals["TIMER_WAKEUP_MS"] = vals["TIMER_WAKEUP_US"] / 1000
    if not re.search(r"\besp_sleep_enable_timer_wakeup\s*\(\s*TIMER_WAKEUP_US\s*\)\s*;", src):
        raise Setup(f"{FW}: expected deep-sleep timer registration with TIMER_WAKEUP_US")
    return vals


def bench_constants(root):
    """Bench sketch constant -> (expression, line number), ignoring comments."""
    src = sketch_code(root, BENCH)
    bench = {}
    for no, line in enumerate(src.splitlines(), 1):
        m = re.search(r"\bstatic\s+(?:const\s+)?(?:unsigned\s+)?\w+\s+(\w+)\s*=\s*([^;]+);", line)
        if m:
            bench[m.group(1)] = (m.group(2).strip(), no)
    for name, _, _ in BENCH_CONSTS:
        if name not in bench:
            raise Setup(f"{BENCH}: {name} not found")
        num(bench[name][0])
    if not re.search(r"\bif\s*\(\s*millis\s*\(\s*\)\s*-\s*last\s*>=\s*CYCLE_MS\s*\)\s*\{"
                     r"\s*last\s*=\s*millis\s*\(\s*\)\s*;\s*press\s*\(\s*nextIsA\s*\)\s*;", src):
        raise Setup(f"{BENCH}: expected automatic press guarded by CYCLE_MS")
    return bench


def check(root):
    vals = firmware(root)
    bench = bench_constants(root)
    vals["BENCH_DELTA"] = num(bench["pressDelta"][0])
    vals["BENCH_CYCLE_S"] = num(bench["CYCLE_MS"][0]) / 1000
    pins = {int(vals[n]): n for n in PIN_CLAIMS}
    errors, notes, found = [], [], set()
    wiring_pins, claimed_pins = set(), set()
    for rel in DOCS:
        excl = [re.compile(p) for f, p, _ in EXCLUDED if f == rel]
        hit = set()
        claims = 0
        for no, line in enumerate(read(root, rel).splitlines(), 1):
            where = f"{rel}:{no}"
            if any(p.search(line) for p in excl):
                hit.update(p.pattern for p in excl if p.search(line))
                continue
            covered = set()
            for pin, regexes in PIN_CLAIMS.items():
                for rx in regexes:
                    for m in re.finditer(rx, line):
                        claims += 1
                        claimed_pins.add(pin)
                        covered.add(m.start(1))
                        if int(m.group(1)) != vals[pin]:
                            errors.append(f"{where}: GPIO{m.group(1)} claimed for {pin}, firmware has {vals[pin]}")
                        elif rel.endswith("WIRING.md"):
                            wiring_pins.add(int(m.group(1)))
            for m in re.finditer(r"GPIO(\d+)", line):
                if m.start(1) in covered:
                    continue
                if int(m.group(1)) not in pins:
                    errors.append(f"{where}: GPIO{m.group(1)} is not a firmware pin")
                else:
                    notes.append(f"{where}: GPIO{m.group(1)} unchecked (no role phrase)")
            for label, rx, key in CONST_CLAIMS:
                for m in re.finditer(rx, line):
                    found.add(rx)
                    if Fraction(m.group(1)) != vals[key]:
                        errors.append(f"{where}: {label} {m.group(1)} claimed, firmware {key}={float(vals[key]):g}")
        for p in [p for f, p, _ in EXCLUDED if f == rel]:
            if p not in hit:
                raise Setup(f"{rel}: exclusion {p!r} matches no line (stale)")
        if rel != DOCS[0] and not claims:
            raise Setup(f"{rel}: no pin claim recognised (update PIN_CLAIMS?)")
    unclaimed = [n for n in PIN_CLAIMS if n not in claimed_pins]
    if unclaimed:
        raise Setup("no current doc line claims: " + ", ".join(unclaimed) + " (update PIN_CLAIMS or the docs)")
    missing = [f"{label}: {rx}" for label, rx, _ in CONST_CLAIMS if rx not in found]
    if missing:
        raise Setup("expected constant claim not found in docs (update CONST_CLAIMS?): " + "; ".join(missing))
    for no, line in enumerate(read(root, SVG).splitlines(), 1):
        for n in re.findall(r">GPIO(\d+)<", line):
            if int(n) not in wiring_pins:
                errors.append(f"{SVG}:{no}: GPIO{n} label is not a pin BENCH_WIRING.md verifiably uses")
    for name, fw_key, declared in BENCH_CONSTS:
        expr, no = bench[name]
        value = num(expr)
        production = vals[fw_key]
        if declared is None:
            if value != production:
                errors.append(f"{BENCH}:{no}: {name}={value} differs from firmware {fw_key}={production}")
            continue
        declared_bench, declared_production = declared
        if production != declared_production:
            errors.append(f"{BENCH}:{no}: firmware {fw_key}={production} differs from declared production value "
                          f"{declared_production} for {name}")
        elif value not in (declared_bench, declared_production):
            errors.append(f"{BENCH}:{no}: {name}={value} differs from firmware {fw_key}={production} "
                          f"and declared intentional bench value {declared_bench}")
    return errors, notes


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    try:
        errors, notes = check(ap.parse_args(argv).root)
    except Setup as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    for line in notes:
        print(f"note: {line}")
    for line in errors:
        print(f"MISMATCH: {line}")
    print(f"{'FAIL' if errors else 'OK'}: {len(errors)} mismatch(es), {len(notes)} unchecked mention(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
