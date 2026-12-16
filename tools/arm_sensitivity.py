"""Read-only: show how the two-spoke arm's pad-to-rocker geometry moves with its inputs.

  python3 tools/arm_sensitivity.py [--delta MM] [--delta-deg DEG] [--swing DEG]

Reads shaft_y (wall_bracket.scad) and spoke_angle, pad_radius, pad_r
(arm_two_spoke.scad). Felt 2 mm, rocker face 9 mm and out-tilted half face
10.2 mm are the docs/LIGHT_SWITCH.md stroke-budget figures (not in CAD).

Formulas (Y out from the wall, phi = spoke angle from -Y, swing s toward the wall):
  pad_reach(phi) = pad_radius * cos(phi) + pad_r + felt     (pad surface toward wall)
  pad_front_y    = shaft_y - pad_reach
  rest clearance = pad_front_y(rest) - face          (face 9 flat, 10.2 tilted)
  press depth    = tilted_face - pad_front_y(phi = spoke_angle - s)
  d(front)/d(shaft_y) = 1; d/d(pad_radius) = -cos(phi); d/d(pad_r or felt) = -1;
  d/d(phi) = pad_radius * sin(phi) per rad (about 0.32 mm/deg at 45 deg, 26 mm).

Force (three different quantities; do not read one as another). Frame: shaft axis X,
pad centre at (Y, Z) = (-R cos phi, R sin phi) from the shaft, pad = disc of radius
pad_r + felt in the YZ plane, rocker face = plane Y = const. A disc touches that plane
at its lowest-Y point, directly below its centre, so the contact normal is exactly Y
at every swing (no separate "contact angle"; phi is the spoke angle, 45 at rest,
34 at an 11 deg swing). With torque T and R = pad_radius:
  F_t   = T / R                      tangential force at the pad centre (a vector along the
                                     arc, not the contact force).
  F_t * sin(phi)                     its projection on Y (wall-directed) = 3.8 N at 34 deg.
  F_t * cos(phi)                     its projection on Z (along the face) = 5.6 N at 34 deg.
  contact normal N (statics, virtual work): the contact force acts along Y at lever
  R sin(phi); sliding friction mu adds a lever R cos(phi) + disc radius:
     N = T / (R sin(phi) + mu (R cos(phi) + disc radius)),  frictionless N = F_t / sin(phi).
mu is not in the repo, so N is printed frictionless (an upper bound for a sliding pad)
and for illustrative mu values only. The rocker tilt (a few degrees) and the actual
servo stall torque are ignored. docs/LIGHT_SWITCH.md quotes "about 5.5 N normal to the
rocker face"; that is not reproduced here (see the printed note).

Descriptive only: no pass/fail, tolerance, fit claim or print approval. Nothing
is written or rendered. Exit 0 on success, 2 on unreadable CAD or invalid option.
"""

import argparse
from decimal import Decimal, DecimalException
from math import acos, asin, cos, degrees, radians, sin
from pathlib import Path
import re
import sys

CAD = Path(__file__).resolve().parent.parent / "cad/light_switch"
FELT, FLAT_FACE, TILTED_FACE = 2.0, 9.0, 10.2
TORQUE_KG_CM = 1.8  # SG90-class nominal at 4.8 V, from docs/LIGHT_SWITCH.md
DOC_NORMAL_N = 5.5  # docs/LIGHT_SWITCH.md "component normal to the rocker face", unreconciled
MU_EXAMPLES = (0.3, 0.5, 1.0)  # illustrative only; no friction value is recorded in the repo
G = 9.80665
SOURCES = (("wall_bracket.scad", ("shaft_y",)),
           ("arm_two_spoke.scad", ("spoke_angle", "pad_radius", "pad_r")))


def read_inputs():
    values = {}
    for fname, names in SOURCES:
        text = (CAD / fname).read_text()
        for name in names:
            found = re.findall(rf"^{name}\s*=\s*(-?\d+(?:\.\d+)?)\s*;", text, re.M)
            if len(found) != 1:
                raise ValueError(f"cannot read {name} from {fname}")
            values[name] = float(found[0])
    values["felt"] = FELT
    return values


def front_y(v, swing=0.0):
    phi = radians(v["spoke_angle"] - swing)
    return v["shaft_y"] - (v["pad_radius"] * cos(phi) + v["pad_r"] + v["felt"])


def metrics(v, swing):
    return {
        "rest pad-to-flat-face clearance": front_y(v) - FLAT_FACE,
        "rest pad-to-tilted-half clearance": front_y(v) - TILTED_FACE,
        f"press depth into tilted half at swing {swing:g} deg": TILTED_FACE - front_y(v, swing),
    }


def positive(text, what, parser):
    try:
        number = Decimal(text)
        if not number.is_finite() or number <= 0:
            raise ValueError
    except (DecimalException, ValueError):
        parser.exit(2, f"INVALID: {what} {text!r} (need a finite value > 0)\n")
    return float(number)


def print_force(v, swing):
    radius, disc = v["pad_radius"], v["pad_r"] + v["felt"]
    torque = TORQUE_KG_CM * G * 10  # N mm
    f_t = torque / radius
    phi = radians(v["spoke_angle"] - swing)
    print(f"  force, nominal {TORQUE_KG_CM:g} kg cm = {torque:.0f} N mm, spoke angle {v['spoke_angle'] - swing:g} deg at swing {swing:g} deg:")
    print(f"    tangential force at pad centre (T/R, along the arc): {f_t:.1f} N")
    print(f"    its projection on the wall direction (x sin phi), not the contact force: {f_t * sin(phi):.1f} N")
    print(f"    its projection along the rocker face (x cos phi): {f_t * cos(phi):.1f} N")
    print(f"    contact normal, frictionless (T/(R sin phi); contact force acts along the face normal): {torque / (radius * sin(phi)):.1f} N")
    lever = radius * cos(phi) + disc
    print("    contact normal with sliding friction mu (T/(R sin phi + mu (R cos phi + disc radius))), "
          "mu NOT measured, illustration only: "
          + ", ".join(f"mu {m:g}: {torque / (radius * sin(phi) + m * lever):.1f} N" for m in MU_EXAMPLES))
    ratio = DOC_NORMAL_N / f_t
    note = (f"    note: docs/LIGHT_SWITCH.md quotes about {DOC_NORMAL_N:g} N 'normal to the rocker face'. That is not the wall-directed "
            f"projection above (a projection of {DOC_NORMAL_N:g} N would need phi = {degrees(asin(ratio)):.0f} deg, above the rest "
            f"angle {v['spoke_angle']:g}); it equals the along-face projection at phi = {degrees(acos(ratio)):.0f} deg "
            f"(swing {v['spoke_angle'] - degrees(acos(ratio)):.0f} deg). The figure is unreconciled, not confirmed or replaced here.")
    print(note)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--delta", default="1", help="length change, mm (default 1)")
    parser.add_argument("--delta-deg", default="1", help="spoke angle change, deg (default 1)")
    parser.add_argument("--swing", default="11", help="press swing for the depth row, deg (default 11)")
    args = parser.parse_args()
    d = positive(args.delta, "--delta", parser)
    dd = positive(args.delta_deg, "--delta-deg", parser)
    swing = positive(args.swing, "--swing", parser)
    try:
        nominal = read_inputs()
    except (OSError, ValueError) as error:
        parser.exit(2, f"INVALID: {error}\n")

    base = metrics(nominal, swing)
    print("Two-spoke arm pad/rocker sensitivity, one input at a time (mm), from the arm and bracket CAD.")
    print("Descriptive only: not a tolerance, acceptance criterion, fit claim or print approval.")
    print(f"Rocker faces from docs/LIGHT_SWITCH.md: flat {FLAT_FACE:g}, out-tilted half {TILTED_FACE:g}; felt {FELT:g}.\n")
    print("Nominal: " + ", ".join(f"{k} {nominal[k]:g}" for k in ("shaft_y", "spoke_angle", "pad_radius", "pad_r")))
    print(f"  pad surface closest to wall at rest: {front_y(nominal):.2f}")
    for name, value in base.items():
        print(f"  {name}: {value:.2f}")
    print_force(nominal, swing)
    changes = (("shaft_y", d, "shaft_y (shaft distance from wall)", "mm"),
               ("pad_radius", d, "pad_radius (spoke length)", "mm"),
               ("pad_r", d, "pad_r (pad disc radius)", "mm"),
               ("felt", d, "felt layer thickness", "mm"),
               ("spoke_angle", dd, "spoke_angle", "deg"))
    for key, step, label, unit in changes:
        for sign in (1, -1):
            changed = dict(nominal, **{key: nominal[key] + sign * step})
            print(f"\n{label} {sign * step:+g} {unit}:")
            for name, value in metrics(changed, swing).items():
                print(f"  {name}: {value:.2f} ({value - base[name]:+.2f})")
    print("\nMeasure the real arm, felt and mounting; this is not a measurement.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
