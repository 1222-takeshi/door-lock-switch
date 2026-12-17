"""Build a U5 calibration acceptance packet (Markdown on stdout); see docs/BENCH_QUICKSTART.md U5.

  python3 tools/u5_packet.py metadata.json round1.csv round2.csv

Runs the existing 'tools/bench.sh u5-calc' on both rounds; its criteria are not
re-implemented. Never edits firmware. Exit 0 real pass, 2 invalid/incomplete,
3 fail or stop, 4 synthetic (format example, never a physical pass).
"""

import argparse
from decimal import Decimal, DecimalException
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
FIRMWARE = HERE.parent / "firmware" / "door_lock.ino"
TEXT = ("meter_model", "supply_model", "wiring_photo")
OHMS = ("r_top_ohm", "r_bot_ohm")
BUILD = ("initial_adc_cal", "initial_divider_ratio", "verify_adc_cal", "verify_divider_ratio")
HASHES = ("initial_csv_sha256", "verify_csv_sha256")
TOL = Decimal("0.00005")  # the calculator prints 4 decimals


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate field {key}")
        obj[key] = value
    return obj


def positive(value):
    return isinstance(value, Decimal) and value.is_finite() and value > 0


def valid_build_value(value):
    return positive(value) and Decimal("0.5") <= value <= 5  # bench.sh u5 range


def candidate_pairs(text, initial_ratio):
    cand = re.search(r"candidate = .* = (\d+\.\d+)$", text, re.M)
    alt = re.search(r"DIVIDER_RATIO (\d+\.\d+) is built instead, the matching ADC_CAL candidate is (\d+\.\d+)", text)
    pairs = [(initial_ratio, Decimal(cand.group(1)) if cand else None)]
    if alt:
        pairs.append(tuple(map(Decimal, alt.groups())))
    return pairs


def paired_adc_cal(pairs, ratio):
    return next((cal for expected, cal in pairs if abs(ratio - expected) <= TOL), None)


def check_meta(meta):
    if not isinstance(meta, dict):
        raise ValueError("metadata must be a JSON object")
    issues = [f"UNKNOWN: {k}" for k in meta if k not in ("schema", "synthetic", *TEXT, *OHMS, *BUILD, *HASHES)]
    rules = [("schema", lambda v: v == "u5-packet/1"), ("synthetic", lambda v: isinstance(v, bool))]
    rules += [(k, lambda v: isinstance(v, str) and bool(v.strip())) for k in TEXT]
    rules += [(k, positive) for k in OHMS]
    rules += [(k, valid_build_value) for k in BUILD]
    for key, valid in rules:
        if key not in meta or not valid(meta[key]):
            issues.append(f"{'INVALID' if key in meta else 'MISSING'}: {key}")
    for key in HASHES:
        if key in meta and not (isinstance(meta[key], str) and re.fullmatch(r"[0-9a-fA-F]{64}", meta[key])):
            issues.append(f"INVALID: {key}")
    return issues


def read_saved(path):
    if not path.is_file():
        raise ValueError(f"expected a saved file: {path}")
    return path.read_bytes()


def calc(data, *args):
    run = subprocess.run(["sh", str(HERE / "bench.sh"), "u5-calc", "-", *args],
                         input=data, capture_output=True, timeout=60)
    return run.returncode, (run.stdout + run.stderr).decode("utf-8")


def fmt(value):
    return format(value, "f")


def build(meta, paths, data):
    issues = []
    digests = [hashlib.sha256(d).hexdigest() for d in data]
    for key, digest in zip(HASHES, digests[1:]):
        if key in meta and meta[key].lower() != digest:
            issues.append(f"INVALID: sha256 mismatch: {key.split('_')[0]} CSV")
    if digests[1] == digests[2]:
        issues.append("INVALID: initial and verification CSV are the same file contents")
    if not meta["synthetic"] and any(b"SYNTHETIC" in d[:1024] for d in data[1:]):
        issues.append("INVALID: CSV content says SYNTHETIC but metadata says synthetic=false")
    r1 = calc(data[1], "--cal", fmt(meta["initial_adc_cal"]), "--ratio", fmt(meta["initial_divider_ratio"]),
              "--rtop", fmt(meta["r_top_ohm"]), "--rbot", fmt(meta["r_bot_ohm"]))
    r2 = calc(data[2], "--verify", "--cal", fmt(meta["verify_adc_cal"]), "--ratio", fmt(meta["verify_divider_ratio"]))
    for name, (rc, _), ok in (("round 1", r1, (0, 4)), ("round 2", r2, (0, 3))):
        if rc not in ok:
            issues.append(f"INVALID: {name} calculator failed (exit {rc})")
    if r1[0] in (0, 4):
        pairs = candidate_pairs(r1[1], meta["initial_divider_ratio"])
        want = paired_adc_cal(pairs, meta["verify_divider_ratio"])
        if want is None or abs(meta["verify_adc_cal"] - want) > TOL:
            issues.append(f"INVALID: round order: verify build ADC_CAL {fmt(meta['verify_adc_cal'])} / DIVIDER_RATIO "
                          f"{fmt(meta['verify_divider_ratio'])} is not the round-1 candidate (rounds swapped?)")
    if issues:
        result, code = "INCOMPLETE (invalid packet: " + "; ".join(issues) + ")", 2
    elif meta["synthetic"]:
        result, code = "SYNTHETIC format example; no physical result is established", 4
    elif r1[0] == 4:
        result, code = "STOP: round 1 pin voltage above 3.3 V", 3
    elif r2[0] == 3:
        result, code = "RESULT: FAIL (round 2 verification did not pass)", 3
    else:
        result, code = "RESULT: PASS (round 2 verification passed all six points within 0.10 V)", 0
    out = ["# U5 calibration acceptance packet", "", f"Outcome: {result}", f"Exit: exit {code}", "", "## Inputs", ""]
    out += [f"- {label}: `{p}` sha256 `{d}`" for label, p, d in zip(("metadata", "initial CSV", "verify CSV"), paths, digests)]
    out += [f"- {k}: {fmt(meta[k]) if isinstance(meta[k], Decimal) else meta[k]}" for k in ("synthetic", *TEXT, *OHMS, *BUILD)]
    out += ["- wiring photo: reference only; not opened or checked"]
    for name, (rc, text) in (("Round 1 (candidate)", r1), ("Round 2 (verify)", r2)):
        out += ["", f"## {name}: u5-calc exit {rc}, output sha256 {hashlib.sha256(text.encode()).hexdigest()}",
                "", "```", text.rstrip(), "```"]
    if code == 0:
        out += ["", "## Proposed firmware constants (proposal only; firmware is not edited)", "", "```diff",
                "--- a/firmware/door_lock.ino", "+++ b/firmware/door_lock.ino"]
        src = read_saved(FIRMWARE).decode("utf-8")
        for name, key in (("ADC_CAL", "verify_adc_cal"), ("DIVIDER_RATIO", "verify_divider_ratio")):
            line = re.search(rf"^static const float {name} *= *([0-9.]+)f;.*$", src, re.M)
            if line and abs(Decimal(line.group(1)) - meta[key]) > TOL:
                out += ["-" + line.group(0), "+" + line.group(0).replace(line.group(1) + "f", fmt(meta[key]) + "f", 1)]
        out += ["```"]
    print(*out, sep="\n")
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("metadata", "initial_csv", "verify_csv"):
        parser.add_argument(name)
    args = parser.parse_args()
    try:
        paths = [Path(p) for p in (args.metadata, args.initial_csv, args.verify_csv)]
        metadata = read_saved(paths[0])
        meta = json.loads(metadata.decode("utf-8"), parse_int=Decimal, parse_float=Decimal,
                          object_pairs_hook=unique_object)
        issues = check_meta(meta)
        if issues:
            print(*issues, sep="\n")
            return 2
        return build(meta, paths, [metadata, read_saved(paths[1]), read_saved(paths[2])])
    except (OSError, ValueError, DecimalException, RecursionError, subprocess.SubprocessError) as error:
        print(f"INVALID: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
