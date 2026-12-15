"""Compare measured 9 g servo dimensions with the A1 (wall_bracket.scad) nominals.

  python3 tools/servo_dims.py --length 22.4 --width 22.2 --thickness 11.8 --shaft-offset 5.2

Values are calipers readings in mm. Axes follow cad/light_switch/PRINTING.md
"Before printing A1": length = along the shaft axis (CAD X), width = CAD Y,
thickness = CAD Z, shaft offset = shaft centre to body centre along Y.
Nominals are read from wall_bracket.scad, so they cannot drift from the CAD.

Exit 0: every difference <= 1 mm. Exit 3: WARN, some difference > 1 mm.
Exit 2: missing or invalid input. The 1 mm figure is the "about 1 mm" practical
boundary in PRINTING.md (report before printing A1); it is not an acceptance
criterion and no fit is claimed. The CAD is never edited; only a diff is shown.
"""

import argparse
from decimal import Decimal, DecimalException
from pathlib import Path
import re
import sys

SCAD = Path(__file__).resolve().parent.parent / "cad/light_switch/wall_bracket.scad"
BOUNDARY = Decimal(1)
# Length is body_x1 - body_x0 in the CAD.
FIELDS = (("length", "Length along shaft axis (X)"), ("width", "Width (Y)"),
          ("thickness", "Thickness (Z)"), ("shaft_offset", "Shaft offset from body centre"))


def scad_values(text):
    values = {}
    for name in ("body_x0", "body_x1", "body_w_y", "body_h_z", "shaft_offset_y"):
        found = re.findall(rf"^{name}\s*=\s*(-?\d+(?:\.\d+)?)\s*;", text, re.M)
        if len(found) != 1:
            raise ValueError(f"cannot read {name} from {SCAD.name}")
        values[name] = Decimal(found[0])
    return values


def measure(raw):
    value = Decimal(raw)  # raises on text; "nan"/"inf" parse, so check below
    if not value.is_finite():
        raise ValueError("not finite")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for key, label in FIELDS:
        parser.add_argument("--" + key.replace("_", "-"), dest=key, help=label + ", mm")
    args = parser.parse_args()
    try:
        nominal = scad_values(SCAD.read_text())
    except (OSError, ValueError) as error:
        parser.exit(2, f"INVALID: {error}\n")
    nominal["length"] = nominal["body_x1"] - nominal["body_x0"]
    nominal["width"], nominal["thickness"] = nominal["body_w_y"], nominal["body_h_z"]
    nominal["shaft_offset"] = nominal["shaft_offset_y"]

    got, issues = {}, []
    for key, _ in FIELDS:
        raw = getattr(args, key)
        if raw is None:
            issues.append(f"MISSING: --{key.replace('_', '-')}")
            continue
        try:
            got[key] = measure(raw)
            if got[key] < 0 or (got[key] == 0 and key != "shaft_offset"):
                raise ValueError("out of range")
        except (DecimalException, ValueError):
            issues.append(f"INVALID: --{key.replace('_', '-')} {raw!r} (need a finite mm value; > 0, shaft offset >= 0)")
    if issues:
        print(*issues, sep="\n")
        return 2

    over = []
    for key, label in FIELDS:
        diff = got[key] - nominal[key]
        flag = abs(diff) > BOUNDARY
        over += [flag]
        print(f"{label}: measured {got[key]}, nominal {nominal[key]}, diff {diff:+}"
              + (" > 1 mm" if flag else ""))
    changes = {"body_w_y": got["width"], "body_h_z": got["thickness"],
               "shaft_offset_y": got["shaft_offset"],
               "body_x1": nominal["body_x0"] + got["length"]}
    lines = SCAD.read_text().splitlines()
    shown = []
    for name, value in changes.items():
        old = next(l for l in lines if re.match(rf"{name}\s*=", l))
        if nominal[name] != value:
            shown += [f"-{old}", "+" + re.sub(r"(=\s*)-?[\d.]+", rf"\g<1>{value}", old, count=1)]
    print(f"Proposed {SCAD.name} parameter diff (not applied; dependent values such as "
          "cheek_x0, base and tie positions are NOT updated):")
    print(*(shown or ["(none: measured values equal the nominals)"]), sep="\n")
    if any(over):
        print("WARN: a difference is more than about 1 mm. Per PRINTING.md, report these "
              "numbers instead of printing A1. This is a practical boundary, not an "
              "acceptance criterion.")
        return 3
    print("OK: all differences within about 1 mm. No fit is claimed: this is a "
          "dimension comparison only; check the servo in the printed cradle.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
