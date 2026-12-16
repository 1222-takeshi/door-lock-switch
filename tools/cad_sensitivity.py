"""Read-only: show how A1 servo-cradle gaps move for a servo size or shaft-offset change.

  python3 tools/cad_sensitivity.py [--delta MM]

Reads the nominals from cad/light_switch/wall_bracket.scad, then changes one
servo input at a time by +/-delta (default 1 mm; length, width, thickness,
shaft offset) and prints the resulting gap between the servo body and nearby
cradle features, as the current CAD would place them (body X starts at body_x0,
body is centred on Z = 0, body centre Y = shaft_y + shaft_offset_y).
A gap of the same size also results from a printed cradle feature landing
delta mm off, so the table doubles as a print-offset view.

Descriptive only: no pass/fail, no limit, no fit or print approval is implied.
Negative gap = the model volumes would overlap. Nothing is written or rendered.
Exit 0 on success, 2 on an unreadable CAD file or invalid --delta.
"""

import argparse
from decimal import Decimal, DecimalException
from pathlib import Path
import re
import sys

SCAD = Path(__file__).resolve().parent.parent / "cad/light_switch/wall_bracket.scad"
NAMES = ("shaft_y", "shaft_offset_y", "base_y0", "base_y1", "base_top",
         "body_x0", "body_x1", "body_w_y", "body_h_z", "cheek_x0")
CHEEK_TOP = Decimal(9)  # literal in the end-cheek cube: top Z = 9
INPUTS = (("length", "body length (X)"), ("width", "body width (Y)"),
          ("thickness", "body thickness (Z)"), ("shaft_offset", "shaft offset"))


def read_scad(text):
    values = {}
    for name in NAMES:
        found = re.findall(rf"^{name}\s*=\s*(-?\d+(?:\.\d+)?)\s*;", text, re.M)
        if len(found) != 1:
            raise ValueError(f"cannot read {name} from {SCAD.name}")
        values[name] = Decimal(found[0])
    slots = re.search(r"sy\s*=\s*\[\[\s*([\d.]+)\s*,\s*([\d.]+)\s*\]\s*,\s*\[\s*([\d.]+)\s*,\s*([\d.]+)\s*\]\]", text)
    if not slots:
        raise ValueError(f"cannot read zip-tie slot Y ranges from {SCAD.name}")
    values["slot1_y1"], values["slot2_y0"] = Decimal(slots.group(2)), Decimal(slots.group(3))
    values["length"] = values["body_x1"] - values["body_x0"]
    values["width"], values["thickness"] = values["body_w_y"], values["body_h_z"]
    values["shaft_offset"] = values["shaft_offset_y"]
    return values


def gaps(v):
    centre = v["shaft_y"] + v["shaft_offset"]
    lo, hi = centre - v["width"] / 2, centre + v["width"] / 2
    return {
        "body +X end to end cheek": v["cheek_x0"] - (v["body_x0"] + v["length"]),
        "body -Y face to near tie slot": lo - v["slot1_y1"],
        "body +Y face to far tie slot": v["slot2_y0"] - hi,
        "body -Y face to base edge": lo - v["base_y0"],
        "body +Y face to base edge": v["base_y1"] - hi,
        "body bottom to base top": -v["thickness"] / 2 - v["base_top"],
        "body top to cheek top": CHEEK_TOP - v["thickness"] / 2,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--delta", default="1", help="change applied to each input, mm (default 1)")
    args = parser.parse_args()
    try:
        delta = Decimal(args.delta)
        if not delta.is_finite() or delta <= 0:
            raise ValueError
    except (DecimalException, ValueError):
        parser.exit(2, f"INVALID: --delta {args.delta!r} (need a finite mm value > 0)\n")
    try:
        nominal = read_scad(SCAD.read_text())
    except (OSError, ValueError) as error:
        parser.exit(2, f"INVALID: {error}\n")

    base = gaps(nominal)
    print(f"A1 servo-cradle sensitivity, +/-{delta} mm, one input at a time (gaps in mm, from {SCAD.name}).")
    print("Descriptive only: not a tolerance, acceptance criterion, fit claim or print approval.")
    print("Negative gap = model volumes would overlap.\n")
    print("Nominal: " + ", ".join(f"{k} {nominal[k]}" for k, _ in INPUTS))
    for feature, gap in base.items():
        print(f"  {feature}: {gap}")
    for key, label in INPUTS:
        for sign in (1, -1):
            changed = dict(nominal, **{key: nominal[key] + sign * delta})
            print(f"\n{label} {sign * delta:+}:")
            for feature, gap in gaps(changed).items():
                print(f"  {feature}: {gap} ({gap - base[feature]:+})")
    print("\nA printed cradle feature that lands delta mm off moves the matching gap by the "
          "same amount. Measure the real servo and print; use tools/servo_dims.py for calipers.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
