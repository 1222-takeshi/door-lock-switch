"""Read-only: show how the two-spoke arm's pad-to-rocker geometry moves with its inputs.

  python3 tools/arm_sensitivity.py [--delta MM] [--delta-deg DEG] [--swing DEG]
  python3 tools/arm_sensitivity.py --sweep [--swing DEG]
      [--shaft-offsets MM,...] [--foam-tapes MM,...]
      [--print-tols MM,...] [--torque-scales SCALE,...]
      [--rest-angle-offsets DEG,...]
  python3 tools/arm_sensitivity.py --seating-error-sweep [--swing DEG]
  python3 tools/arm_sensitivity.py --rest-trim-sweep [--swing DEG] [--rest-trims DEG,...]
  python3 tools/arm_sensitivity.py --trim-offset-sweep [--swing DEG]
      [--shaft-offsets MM,...] [--rest-trims DEG,...]
  python3 tools/arm_sensitivity.py --seating-fraction-sweep [--swing DEG]
      [--seating-fractions FRACTION,...]
  python3 tools/arm_sensitivity.py --spline-offset-sweep [--swing DEG] [--shaft-offsets MM,...]
  python3 tools/arm_sensitivity.py --spline-teeth-sweep [--swing DEG] [--spline-teeth COUNT,...]
  python3 tools/arm_sensitivity.py --pad-tilt-sweep [--swing DEG]
  python3 tools/arm_sensitivity.py --tape-tolerance-sweep [--swing DEG]
      [--tape-thicknesses MM,...]
  python3 tools/arm_sensitivity.py --felt-compression-sweep [--swing DEG]
  python3 tools/arm_sensitivity.py --thickness-stack-sweep [--swing DEG]
      [--tape-thicknesses MM,...] [--felt-thicknesses MM,...]
  python3 tools/arm_sensitivity.py --plate-protrusion-sweep [--swing DEG] [--plate-offsets MM,...]
  python3 tools/arm_sensitivity.py --bracket-creep-sweep [--swing DEG]
      [--creep-months MONTHS,...] [--creep-drifts MM,...]
  python3 tools/arm_sensitivity.py --plate-dome-sweep [--dome-heights MM,...]
  python3 tools/arm_sensitivity.py --rocker-pivot-offset-sweep [--swing DEG] [--pivot-offsets MM,...]
  python3 tools/arm_sensitivity.py --vertical-offset-sweep [--swing DEG] [--vertical-offsets MM,...]
  python3 tools/arm_sensitivity.py --dome-vertical-sweep [--swing DEG]
      [--dome-heights MM,...] [--vertical-offsets MM,...]
  python3 tools/arm_sensitivity.py --arm-radius-sweep [--swing DEG]
  python3 tools/arm_sensitivity.py --asymmetric-pad-radius-sweep [--swing DEG] [--radius-diffs MM,...]
  python3 tools/arm_sensitivity.py --horn-tolerance-sweep [--swing DEG] [--horn-tolerances MM,...]
  python3 tools/arm_sensitivity.py --arm-flex-sweep [--swing DEG] [--flex-deflections DEG,...]
  python3 tools/arm_sensitivity.py --horn-flex-sweep [--swing DEG] [--horn-twists DEG,...]
  python3 tools/arm_sensitivity.py --command-lag-sweep [--swing DEG] [--lag-fractions FRACTION,...]
  python3 tools/arm_sensitivity.py --rocker-stiffness-sweep [--swing DEG] [--rocker-stiffness-scales SCALE,...]
  python3 tools/arm_sensitivity.py --travel-scale-sweep [--swing DEG] [--travel-scales SCALE,...]
  python3 tools/arm_sensitivity.py --torque-scale-sweep [--swing DEG] [--torque-scales SCALE,...]
  python3 tools/arm_sensitivity.py --inverse-tuning
  python3 tools/arm_sensitivity.py --worst-corner [--axis-ranking]
  python3 tools/arm_sensitivity.py --monte-carlo --rest-trim-mitigation [--rest-trims DEG,...]
  python3 tools/arm_sensitivity.py --monte-carlo --mc-axis-ranking
  python3 tools/arm_sensitivity.py --monte-carlo --mc-cancel-fraction [--cancel-fraction-range LOW,HIGH]
  python3 tools/arm_sensitivity.py --monte-carlo --mc-delta-fractions
  python3 tools/arm_sensitivity.py --monte-carlo [--correlated-draws] [--shaft-tilt-correlations CORR,...]
      [--tolerance-axes] [--horn-tolerances MM,...] [--tape-thicknesses MM,...]

Reads shaft_y (wall_bracket.scad) and spoke_angle, pad_radius, pad_r
(arm_two_spoke.scad). The sweep also reads shaft_offset_y. Felt 2 mm, rocker
face 9 mm and out-tilted half face 10.2 mm are the docs/LIGHT_SWITCH.md
stroke-budget figures (not in CAD).

Formulas (Y out from the wall, phi = spoke angle from -Y, swing s toward the wall):
  pad_reach(phi) = pad_radius * cos(phi) + pad_r + felt     (pad surface toward wall)
  pad_front_y    = shaft_y - pad_reach
  rest clearance = pad_front_y(rest) - face          (face 9 flat, 10.2 tilted)
  press depth    = tilted_face - pad_front_y(phi = spoke_angle - s)
  d(front)/d(shaft_y) = 1; d/d(pad_radius) = -cos(phi); d/d(pad_r or felt) = -1;
  d/d(phi) = pad_radius * sin(phi) per rad (about 0.32 mm/deg at 45 deg, 26 mm).

Unit-variation sweep (--sweep): varies inputs in a Cartesian grid using the same
geometry and force projection model:
  - servo shaft offset delta (mm from CAD shaft_offset_y = 5.2 mm; in the fixed
    bracket cradle, body_y = shaft_y + shaft_offset_y stays fixed so +delta
    moves the shaft toward the wall: shaft_y decreases by delta),
  - foam-tape thickness under the bracket (mm >= 0; shifts shaft_y out by +foam),
  - print tolerance (mm net Y-stackup offset; + shifts shaft_y out / wider rest
    clearance, - shifts closer to the wall / tighter clearance),
  - servo supply/torque scale (> 0 multiplier on nominal 1.8 kg cm at 4.8 V),
  - optional rest-angle offset (deg added to spoke_angle, with the resulting
    angle on the model's 0-180 deg cosine branch; positive offsets increase
    rest clearance and required swing).
Target press depth is the nominal depth at --swing (default 11 deg -> 1.75 mm).
Each row reports rest clearance (flat and out-tilted faces), first-touch swing
to the out-tilted half, required swing for the target depth, whether required
swing lies inside the existing 11-15 deg firmware/docs tuning range, and the
wall-direction force projection (F_t * sin phi) at the required swing.

The seating-error sweep holds the other inputs nominal and rotates the whole
arm by -3 to +3 deg in 1 deg steps. Positive error increases the upper spoke's
angle from -Y and decreases the lower spoke's angle from -Y. Both pads use
the same nominal target press depth.

The servo rest-angle trim sweep evaluates stated trim offsets around the
90 deg rest angle (framed as a deliberate rest-angle trim, distinct from the
#247 rest-angle seating error axis), reporting the trimmed rest angle, flat
and out-tilted rest clearances, first touch and required swing for both pads
at nominal arm and bracket geometry.

The combined rest-angle trim and shaft offset sweep pairs stated shaft-offset
deltas (#207) with stated deliberate servo rest-angle trims around 90 deg (#448)
at nominal geometry, reporting both pads' flat and out-tilted rest clearances,
first touch and required swing across the combined grid, together with the
rest-angle trim needed at each stated shaft offset (offset grid corners and
centre) to bring the required swing back to the nominal reference swing.

The horn spline tooth count sweep evaluates stated horn spline tooth counts
around the #266 25-tooth assumption at nominal arm and bracket geometry,
reporting the angular step per tooth (360 / teeth) and the resulting flat and
out-tilted rest clearances, first touch and required swing for both pads under
a one-tooth seating error in either direction.

The adhesive pad tilt sweep uses the wall bracket's pad height to model a
linear wall-normal offset, and compares the default grid with and without
per-unit seating cancellation at the center of the adhesive pad.

The seating-cancellation fraction sweep evaluates stated fractions from 0% to
100% of per-unit bracket seating cancellation across the default 81-row grid,
reporting the required swing range and the in-window fraction at each level.

The adhesive tape thickness tolerance sweep evaluates stated tape thicknesses
around the nominal 1 mm foam case (framed as a manufacturing tolerance band,
distinct from the #228 foam ageing axis), reporting single-point clearances,
first touch, required swing, and the 27-row fixed-tape grid swing range and
in-window fraction across the band.

The combined thickness stack sweep pairs foam tape thickness (#228/#424) and
remaining arm pad felt thickness (#261) at nominal arm and bracket geometry,
reporting how the two thickness contributions stack on rest clearances, first
touch, required swing and wall-directed force projection across their
favourable and adverse ends.

The wall plate protrusion sweep assumes the rocker follows the plate. In the
nominal rocker frame, +1 mm of protrusion moves the whole servo assembly 1 mm
toward the rocker, matching the geometry of a +1 mm shaft-offset delta.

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
from itertools import product
from math import acos, asin, cos, degrees, isfinite, pi, radians, sin, sqrt, tan
from pathlib import Path
from random import Random
import re
from statistics import NormalDist, pstdev, quantiles
import sys

CAD = Path(__file__).resolve().parent.parent / "cad/light_switch"
FELT, FLAT_FACE, TILTED_FACE = 2.0, 9.0, 10.2
TORQUE_KG_CM = 1.8  # SG90-class nominal at 4.8 V, from docs/LIGHT_SWITCH.md
DOC_NORMAL_N = 5.5  # docs/LIGHT_SWITCH.md "component normal to the rocker face", unreconciled
MU_EXAMPLES = (0.3, 0.5, 1.0)  # illustrative only; no friction value is recorded in the repo
G = 9.80665
TUNED_SWING_MIN = 11.0  # existing firmware/docs tuning range (docs/LIGHT_SWITCH.md, door_lock.ino)
TUNED_SWING_MAX = 15.0
SWING_EPS = 1e-9
DEFAULT_SHAFT_OFFSETS = "-1,0,1"    # mm delta from CAD shaft_offset_y (PRINTING.md ~1 mm check)
DEFAULT_FOAM_TAPES = "0,0.5,1"      # mm under bracket (docs/LIGHT_SWITCH.md 0 to ~1 mm)
DEFAULT_PRINT_TOLS = "-0.5,0,0.5"   # mm FDM Y-stackup (PRINTING.md ~0.5 mm normal)
DEFAULT_TORQUE_SCALES = "0.8,1,1.2" # multiplier on nominal 1.8 kg cm (supply/unit variation)
DEFAULT_REST_ANGLE_OFFSETS = "0"    # deg delta on CAD spoke_angle (rest angle)
DEFAULT_PLATE_OFFSETS = "-1,0,1"   # mm delta from the U0-measured plate face
DEFAULT_CREEP_MONTHS = "6,12"     # elapsed-time analysis inputs
DEFAULT_CREEP_DRIFTS = "0,0.5,1"  # mm of outward assembly drift, analysis inputs
DEFAULT_DOME_HEIGHTS = "0,0.5,1.0,1.5"  # mm of assumed rise at the rocker centre
DEFAULT_PIVOT_OFFSETS = "-4,-2,0,2,4"  # mm along the rocker face from the nominal center
DEFAULT_VERTICAL_OFFSETS = "-3,-1.5,0,1.5,3"  # mm servo centre offset above/below rocker centre, analysis inputs
DEFAULT_RADIUS_DIFFS = "-2,-1,0,1,2"   # mm delta on the upper pad's pad_radius, analysis inputs
DEFAULT_HORN_TOLERANCES = "-0.5,-0.25,0,0.25,0.5"  # mm horn hole position tolerance around nominal R=26 mm, analysis inputs
DEFAULT_ROCKER_STIFFNESS_SCALES = "0.75,1,1.5,2"
DEFAULT_TRAVEL_SCALES = "0.8,1,1.2,1.5"  # required press travel multipliers, analysis inputs
DEFAULT_TORQUE_SCALE_SWEEP = "0.7,0.85,1,1.15"
DEFAULT_FLEX_DEFLECTIONS = "0,1,2,3"
DEFAULT_HORN_TWISTS = "0,1,2,3"
DEFAULT_LAG_FRACTIONS = "0,0.10,0.25,0.50"
DEFAULT_SEATING_FRACTIONS = "0,0.25,0.5,0.75,1"  # seating-cancellation fractions (0% to 100%), analysis inputs
DEFAULT_TAPE_THICKNESSES = "0.8,0.9,1,1.1,1.2"  # mm adhesive tape thickness around nominal 1 mm foam case, analysis inputs
DEFAULT_THICKNESS_STACK_TAPES = "0,0.25,0.5,0.8,0.9,1,1.1,1.2"  # mm foam tape (#228 ageing + #424 tolerance), analysis inputs
DEFAULT_FELT_THICKNESSES = "2,1.5,1"  # mm remaining arm pad felt (#261 nominal and compressed), analysis inputs
DEFAULT_REST_TRIMS = "-3,-2,-1,0,1,2,3"  # deg deliberate trim offsets around 90 deg rest angle, analysis inputs
NOMINAL_SERVO_REST_ANGLE = 90.0  # deg nominal firmware/bench rest angle (docs/LIGHT_SWITCH.md, door_lock.ino)
NOMINAL_TAPE_THICKNESS = 1.0  # mm nominal adhesive foam tape case (#424)
SEATING_ERRORS = range(-3, 4)
ASSUMED_SPLINE_TEETH = 25  # analysis input for the 9 g servo class
DEFAULT_SPLINE_TEETH = "20,25,30"  # horn spline tooth counts around the #266 25-tooth assumption, analysis inputs
PAD_TILTS = (0, 0.25, 0.5, 0.75, 1)
COMPRESSED_FELT_THICKNESSES = (1.5, 1.0)
MONTE_CARLO_SEED = 351
MONTE_CARLO_DRAWS = 10_000
DEFAULT_SHAFT_TILT_CORRELATIONS = "0,0.5,0.9"  # shaft-offset vs pad-tilt correlation analysis inputs
_STANDARD_NORMAL = NormalDist()
SOURCES = (("wall_bracket.scad", ("shaft_y",)),
           ("arm_two_spoke.scad", ("spoke_angle", "pad_radius", "pad_r")))
SWEEP_VALUE_OPTS = ("--shaft-offsets", "--foam-tapes", "--print-tols", "--torque-scales",
                    "--rest-angle-offsets", "--rest-trims", "--spline-teeth", "--plate-offsets",
                    "--rocker-stiffness-scales",
                    "--travel-scales", "--flex-deflections", "--horn-twists", "--lag-fractions",
                    "--seating-fractions", "--tape-thicknesses", "--felt-thicknesses",
                    "--pivot-offsets",
                    "--vertical-offsets", "--dome-heights", "--creep-months", "--creep-drifts",
                    "--radius-diffs", "--horn-tolerances", "--shaft-tilt-correlations")


def read_inputs(sweep=False, *, pad_tilt=False):
    values = {}
    for fname, names in SOURCES:
        if sweep and fname == "wall_bracket.scad":
            names += ("shaft_offset_y",)
        if pad_tilt and fname == "wall_bracket.scad":
            names += ("pad_h",)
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


def swing_for_front_y(v, target_y):
    cos_phi = (v["shaft_y"] - target_y - (v["pad_r"] + v["felt"])) / v["pad_radius"]
    if 1.0 < cos_phi <= 1.0 + 1e-12:
        cos_phi = 1.0
    elif -1.0 - 1e-12 <= cos_phi < -1.0:
        cos_phi = -1.0
    if cos_phi < -1.0 or cos_phi > 1.0:
        return None
    return v["spoke_angle"] - degrees(acos(cos_phi))


def tangential_force(v, torque_scale=1.0):
    torque = TORQUE_KG_CM * G * 10  # N mm
    return torque / v["pad_radius"] * torque_scale


def wall_force_projection(v, swing, torque_scale=1.0):
    torque = TORQUE_KG_CM * G * 10  # N mm
    f_t = torque / v["pad_radius"]
    phi = radians(v["spoke_angle"] - swing)
    return f_t * sin(phi) * torque_scale


def in_tuned_range(req_swing):
    return (req_swing is not None
            and (TUNED_SWING_MIN - SWING_EPS) <= req_swing <= (TUNED_SWING_MAX + SWING_EPS))


def metrics(v, swing):
    return {
        "rest pad-to-flat-face clearance": front_y(v) - FLAT_FACE,
        "rest pad-to-tilted-half clearance": front_y(v) - TILTED_FACE,
        f"press depth into tilted half at swing {swing:g} deg": TILTED_FACE - front_y(v, swing),
    }


def positive(text, what, parser):
    try:
        number = Decimal(text)
        if not number.is_finite():
            raise ValueError
        value = float(number)
        if not isfinite(value) or value <= 0:
            raise ValueError
    except (DecimalException, ValueError):
        parser.exit(2, f"INVALID: {what} {text!r} (need a finite value > 0)\n")
    return value


def parse_number_list(text, what, parser, *, allow_negative=True, allow_zero=True,
                      minimum=None, maximum=None):
    parts = text.split(",")
    values = []
    for raw in parts:
        item = raw.strip()
        if not item:
            parser.exit(2, f"INVALID: {what} {text!r} (empty list item)\n")
        try:
            number = Decimal(item)
            if not number.is_finite():
                raise ValueError
            if not allow_negative and number < 0:
                raise ValueError
            if not allow_zero and number == 0:
                raise ValueError
            value = float(number)
            if not isfinite(value) or (value == 0 and number != 0):
                raise ValueError
            if minimum is not None and number < minimum:
                raise ValueError
            if maximum is not None and number > maximum:
                raise ValueError
        except (DecimalException, ValueError):
            if not allow_negative and not allow_zero:
                need = "finite values > 0"
            elif not allow_negative:
                need = "finite values >= 0"
            else:
                need = "finite values"
            if minimum is not None and maximum is not None:
                need += f" from {minimum:g} to {maximum:g}"
            elif minimum is not None:
                need += f" and >= {minimum:g}"
            elif maximum is not None:
                need += f" and <= {maximum:g}"
            parser.exit(2, f"INVALID: {what} {text!r} (need comma-separated {need})\n")
        values.append(value)
    return values


def parse_int_list(text, what, parser, *, minimum=1):
    parts = text.split(",")
    values = []
    for raw in parts:
        item = raw.strip()
        if not item:
            parser.exit(2, f"INVALID: {what} {text!r} (empty list item)\n")
        if not re.fullmatch(r"[+-]?[0-9]+", item):
            parser.exit(2, f"INVALID: {what} {text!r} (need comma-separated integers >= {minimum})\n")
        try:
            value = int(item)
        except ValueError:
            parser.exit(2, f"INVALID: {what} {text!r} (need comma-separated integers >= {minimum})\n")
        if value < minimum:
            parser.exit(2, f"INVALID: {what} {text!r} (need comma-separated integers >= {minimum})\n")
        values.append(value)
    return values


def normalize_argv(argv):
    """Preserve existing option abbreviations and attach negative-leading list values."""
    out = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        option, separator, value = arg.partition("=")
        # These prefixes resolved to --torque-scales before the standalone sweep.
        if option.startswith("--t") and "--torque-scale".startswith(option):
            arg = f"--torque-scales{separator}{value}"
        if option in ("--ar", "--arm", "--arm-"):
            arg = f"--arm-radius-sweep{separator}{value}"
        if option in ("--c", "--co"):
            arg = f"--command-lag-sweep{separator}{value}"
        if option in ("--sh", "--sha", "--shaf", "--shaft", "--shaft-"):
            arg = f"--shaft-offsets{separator}{value}"
        if option in ("--se", "--sea", "--seat", "--seati", "--seatin", "--seating", "--seating-"):
            arg = f"--seating-error-sweep{separator}{value}"
        if option in ("--do", "--dom", "--dome", "--dome-"):
            arg = f"--dome-heights{separator}{value}"
        if option in ("--fe", "--fel", "--felt", "--felt-"):
            arg = f"--felt-compression-sweep{separator}{value}"
        if option in ("--re", "--res", "--rest", "--rest-"):
            arg = f"--rest-angle-offsets{separator}{value}"
        if option in ("--sp", "--spl", "--spli", "--splin", "--spline", "--spline-"):
            arg = f"--spline-offset-sweep{separator}{value}"
        if option == "--h":
            arg = f"--help{separator}{value}"
        if option == "--horn-t":
            arg = f"--horn-twists{separator}{value}"
        if (arg in SWEEP_VALUE_OPTS and i + 1 < len(argv)
                and argv[i + 1].startswith("-")
                and not argv[i + 1].startswith("--")
                and argv[i + 1] != "-h"):
            out.append(f"{arg}={argv[i + 1]}")
            i += 2
            continue
        out.append(arg)
        i += 1
    return out


def discrepancy_note(v):
    torque = TORQUE_KG_CM * G * 10
    f_t = torque / v["pad_radius"]
    ratio = DOC_NORMAL_N / f_t
    return (f"docs/LIGHT_SWITCH.md quotes about {DOC_NORMAL_N:g} N 'normal to the rocker face'. "
            f"That is not the wall-directed projection above (a projection of {DOC_NORMAL_N:g} N "
            f"would need phi = {degrees(asin(ratio)):.0f} deg, above the rest angle {v['spoke_angle']:g}); "
            f"it equals the along-face projection at phi = {degrees(acos(ratio)):.0f} deg "
            f"(swing {v['spoke_angle'] - degrees(acos(ratio)):.0f} deg). "
            f"The figure is unreconciled, not confirmed or replaced here.")


def print_force(v, swing):
    radius, disc = v["pad_radius"], v["pad_r"] + v["felt"]
    torque = TORQUE_KG_CM * G * 10  # N mm
    f_t = torque / radius
    phi = radians(v["spoke_angle"] - swing)
    print(f"  force, nominal {TORQUE_KG_CM:g} kg cm = {torque:.0f} N mm, spoke angle {v['spoke_angle'] - swing:g} deg at swing {swing:g} deg:")
    print(f"    tangential force at pad centre (T/R, along the arc): {f_t:.1f} N")
    print(f"    its projection on the wall direction (x sin phi), not the contact force: {wall_force_projection(v, swing):.1f} N")
    print(f"    its projection along the rocker face (x cos phi): {f_t * cos(phi):.1f} N")
    print(f"    contact normal, frictionless (T/(R sin phi); contact force acts along the face normal): {torque / (radius * sin(phi)):.1f} N")
    lever = radius * cos(phi) + disc
    print("    contact normal with sliding friction mu (T/(R sin phi + mu (R cos phi + disc radius))), "
          "mu NOT measured, illustration only: "
          + ", ".join(f"mu {m:g}: {torque / (radius * sin(phi) + m * lever):.1f} N" for m in MU_EXAMPLES))
    print(f"    note: {discrepancy_note(v)}")


def sweep_rows(nominal, target_y, shaft_offsets, foam_tapes, print_tols, torque_scales,
               rest_angle_offsets=(0.0,), *, cancel_seating=False, cancel_fraction=None):
    if cancel_fraction is None:
        cancel_fraction = 1.0 if cancel_seating else 0.0
    elif cancel_seating:
        raise ValueError("cannot specify both cancel_seating and cancel_fraction")
    if not isfinite(cancel_fraction) or not 0.0 <= cancel_fraction <= 1.0:
        raise ValueError("cancel_fraction must be finite and from 0 to 1")
    rows = []
    for shaft_off, foam, print_tol, torque_scale, rest_angle_off in product(
        shaft_offsets, foam_tapes, print_tols, torque_scales, rest_angle_offsets
    ):
        shaft_y = nominal["shaft_y"]
        if cancel_fraction == 0.0:
            shaft_y = shaft_y - shaft_off + foam + print_tol
        elif cancel_fraction < 1.0:
            shaft_y = shaft_y + (1.0 - cancel_fraction) * (-shaft_off + foam + print_tol)
        if not isfinite(shaft_y):
            raise ValueError("combined shaft, foam and print offsets overflow")
        spoke_angle = nominal["spoke_angle"] + rest_angle_off
        if not 0.0 <= spoke_angle <= 180.0:
            raise ValueError(f"--rest-angle-offsets value {rest_angle_off:g} gives a rest angle "
                             "outside the modelled 0-180 deg range")
        varied = dict(nominal, shaft_y=shaft_y, spoke_angle=spoke_angle)
        rest_flat = front_y(varied) - FLAT_FACE
        rest_tilt = front_y(varied) - TILTED_FACE
        touch_swing = swing_for_front_y(varied, TILTED_FACE)
        req_swing = swing_for_front_y(varied, target_y)
        in_range = in_tuned_range(req_swing)
        wall_f = wall_force_projection(varied, req_swing, torque_scale) if req_swing is not None else None
        if wall_f is not None and not isfinite(wall_f):
            raise ValueError(f"wall force overflows at torque scale {torque_scale:g}")
        rows.append({
            "shaft_offset": shaft_off,
            "foam_tape": foam,
            "print_tol": print_tol,
            "torque_scale": torque_scale,
            "rest_angle_offset": rest_angle_off,
            "rest_flat": rest_flat,
            "rest_tilt": rest_tilt,
            "touch_swing": touch_swing,
            "req_swing": req_swing,
            "in_tuned_range": in_range,
            "wall_force": wall_f,
        })
    return rows


def _fmt_signed(value):
    if abs(value) < 5e-10:
        return "0"
    return f"{value:+g}"


def _fmt_num(value):
    if value is None:
        return "n/a"
    if abs(value) < 5e-10:
        value = 0.0
    return f"{value:.2f}"


def print_table(headers, rows):
    widths = [max(len(header), *(len(row[i]) for row in rows)) for i, header in enumerate(headers)]
    print("| " + " | ".join(header.rjust(width) for header, width in zip(headers, widths)) + " |")
    print("| " + " | ".join("-" * width for width in widths) + " |")
    for row in rows:
        print("| " + " | ".join(cell.rjust(width) for cell, width in zip(row, widths)) + " |")


def print_seating_error_sweep(nominal, swing):
    target_y = front_y(nominal, swing)
    upper_rows = sweep_rows(nominal, target_y, (0,), (0,), (0,), (1,), SEATING_ERRORS)
    lower_rows = sweep_rows(nominal, target_y, (0,), (0,), (0,), (1,), [-error for error in SEATING_ERRORS])

    print("Two-spoke arm seating error at nominal geometry (descriptive analysis).")
    print(f"Grid: {SEATING_ERRORS.start:+d} to {SEATING_ERRORS[-1]:+d} deg in {SEATING_ERRORS.step} deg steps.")
    print("Positive error rotates the upper pad farther from the wall at rest and the lower pad closer.")
    print(f"Both pads target {TILTED_FACE - target_y:.2f} mm of press depth into the out-tilted half "
          f"(nominal depth at {swing:g} deg swing).")
    print("Required swing is measured from the seated rest position toward the wall. "
          f"The existing tuning range is {TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg.")
    print("Negative swing means the pad is already past the target at rest.\n")

    headers = ("error (deg)", "upper flat (mm)", "upper tilted (mm)", "upper swing (deg)",
               "lower flat (mm)", "lower tilted (mm)", "lower swing (deg)")
    table_rows = [
        (_fmt_signed(error), *(_fmt_num(row[key]) for row in (upper, lower)
                               for key in ("rest_flat", "rest_tilt", "req_swing")))
        for error, upper, lower in zip(SEATING_ERRORS, upper_rows, lower_rows)
    ]
    print_table(headers, table_rows)


def print_rest_trim_sweep(nominal, swing, trim_offsets):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --rest-trim-sweep")
    if not isfinite(nominal["shaft_y"]):
        raise ValueError("nominal shaft_y must be finite for --rest-trim-sweep")
    if not isfinite(nominal["spoke_angle"]) or not 0.0 <= nominal["spoke_angle"] <= 180.0:
        raise ValueError("nominal spoke_angle must be finite and from 0 to 180 deg for --rest-trim-sweep")
    if not isfinite(nominal["pad_r"]) or nominal["pad_r"] < 0:
        raise ValueError("nominal pad_r must be finite and >= 0 for --rest-trim-sweep")
    if not isfinite(nominal["felt"]) or nominal["felt"] < 0:
        raise ValueError("nominal felt must be finite and >= 0 for --rest-trim-sweep")
    if not isfinite(swing) or swing <= 0 or swing > nominal["spoke_angle"]:
        raise ValueError("--swing must be finite, > 0 and <= nominal spoke_angle for --rest-trim-sweep")
    if not trim_offsets:
        raise ValueError("--rest-trims must not be empty for --rest-trim-sweep")

    target_y = front_y(nominal, swing)
    nominal_depth = TILTED_FACE - target_y
    if not isfinite(nominal_depth) or nominal_depth <= 0:
        raise ValueError("--swing must give positive nominal press depth for --rest-trim-sweep")

    table_rows = []
    for raw_trim in trim_offsets:
        trim = 0.0 if raw_trim == 0 else raw_trim
        if not isfinite(trim):
            raise ValueError(f"--rest-trims value {raw_trim:g} must be finite")
        rest_angle = NOMINAL_SERVO_REST_ANGLE + trim
        if not isfinite(rest_angle) or not 0.0 <= rest_angle <= 180.0:
            raise ValueError(
                f"--rest-trims value {trim:g} gives a servo rest angle outside 0-180 deg"
            )
        upper_angle = nominal["spoke_angle"] + trim
        lower_angle = nominal["spoke_angle"] - trim
        if not (isfinite(upper_angle) and 0.0 <= upper_angle <= 180.0
                and isfinite(lower_angle) and 0.0 <= lower_angle <= 180.0):
            raise ValueError(
                f"--rest-trims value {trim:g} places a spoke outside the modelled 0-180 deg cosine branch"
            )
        upper, = sweep_rows(nominal, target_y, (0.0,), (0.0,), (0.0,), (1.0,), (trim,))
        lower, = sweep_rows(nominal, target_y, (0.0,), (0.0,), (0.0,), (1.0,), (-trim,))
        if not (isfinite(upper["rest_flat"]) and isfinite(upper["rest_tilt"])
                and isfinite(lower["rest_flat"]) and isfinite(lower["rest_tilt"])):
            raise ValueError(f"rest clearance overflows at rest trim {trim:g}")
        table_rows.append((
            _fmt_signed(trim),
            _fmt_num(rest_angle),
            *(_fmt_num(row[key]) for row in (upper, lower)
              for key in ("rest_flat", "rest_tilt", "touch_swing", "req_swing")),
        ))

    print("Servo rest-angle trim around the 90 deg rest angle at nominal geometry (descriptive analysis).")
    print("Trim offsets are stated analysis inputs framed as a deliberate servo rest-angle trim, "
          "not measurements, distinct from the #247 rest-angle seating error axis.")
    print(f"Nominal configuration (0 deg trim, {NOMINAL_SERVO_REST_ANGLE:g} deg rest angle): "
          f"shaft_y {nominal['shaft_y']:g} mm, spoke_angle {nominal['spoke_angle']:g} deg, "
          f"pad_radius {nominal['pad_radius']:g} mm, pad_r {nominal['pad_r']:g} mm, "
          f"felt {nominal['felt']:g} mm; zero shaft, foam and print offsets and nominal torque.")
    print("Positive trim increases the servo rest angle above 90 deg and rotates the upper pad "
          "farther from the wall at rest while rotating the lower pad closer (adding trim to the "
          "upper spoke angle from -Y and subtracting trim from the lower spoke angle; negative "
          "trim reverses the pads, and the physical upper/lower direction depends on horn mounting).")
    print(f"First touch is at each pad's out-tilted half. Required swing targets {nominal_depth:.2f} mm "
          f"of press depth into the out-tilted half (zero-trim nominal depth at {swing:g} deg swing), "
          "measured from the trimmed rest position toward the wall.")
    print(f"At 0 deg trim ({NOMINAL_SERVO_REST_ANGLE:g} deg rest angle), both pads match the existing "
          f"nominal figures. The existing firmware/docs tuning window is "
          f"{TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg (not a new criterion or threshold).")
    print("Negative rest clearance or negative swing means the pad is already past that face or "
          "target at rest. n/a means the face or target is unreachable in this geometry.\n")
    headers = ("trim (deg)", "rest angle (deg)") + tuple(
        f"{pad} {metric}" for pad in ("upper", "lower")
        for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)", "required swing (deg)")
    )
    print_table(headers, table_rows)


def print_trim_offset_sweep(nominal, swing, shaft_offsets, trim_offsets):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --trim-offset-sweep")
    if not isfinite(nominal["shaft_y"]):
        raise ValueError("nominal shaft_y must be finite for --trim-offset-sweep")
    if "shaft_offset_y" in nominal and not isfinite(nominal["shaft_offset_y"]):
        raise ValueError("nominal shaft_offset_y must be finite for --trim-offset-sweep")
    if not isfinite(nominal["spoke_angle"]) or not 0.0 <= nominal["spoke_angle"] <= 180.0:
        raise ValueError("nominal spoke_angle must be finite and from 0 to 180 deg for --trim-offset-sweep")
    if not isfinite(nominal["pad_r"]) or nominal["pad_r"] < 0:
        raise ValueError("nominal pad_r must be finite and >= 0 for --trim-offset-sweep")
    if not isfinite(nominal["felt"]) or nominal["felt"] < 0:
        raise ValueError("nominal felt must be finite and >= 0 for --trim-offset-sweep")
    if not isfinite(swing) or swing <= 0 or swing > nominal["spoke_angle"]:
        raise ValueError("--swing must be finite, > 0 and <= nominal spoke_angle for --trim-offset-sweep")
    if not shaft_offsets:
        raise ValueError("--shaft-offsets must not be empty for --trim-offset-sweep")
    if not trim_offsets:
        raise ValueError("--rest-trims must not be empty for --trim-offset-sweep")

    target_y = front_y(nominal, swing)
    nominal_depth = TILTED_FACE - target_y
    if not isfinite(nominal_depth) or nominal_depth <= 0:
        raise ValueError("--swing must give positive nominal press depth for --trim-offset-sweep")

    offsets = []
    for raw_off in shaft_offsets:
        shaft_off = 0.0 if raw_off == 0 else raw_off
        if not isfinite(shaft_off):
            raise ValueError(f"--shaft-offsets value {raw_off:g} must be finite")
        if not isfinite(nominal["shaft_y"] - shaft_off):
            raise ValueError(f"shaft_y overflows at shaft offset {shaft_off:g}")
        offsets.append(shaft_off)

    trims = []
    for raw_trim in trim_offsets:
        trim = 0.0 if raw_trim == 0 else raw_trim
        if not isfinite(trim):
            raise ValueError(f"--rest-trims value {raw_trim:g} must be finite")
        rest_angle = NOMINAL_SERVO_REST_ANGLE + trim
        if not isfinite(rest_angle) or not 0.0 <= rest_angle <= 180.0:
            raise ValueError(
                f"--rest-trims value {trim:g} gives a servo rest angle outside 0-180 deg"
            )
        upper_angle = nominal["spoke_angle"] + trim
        lower_angle = nominal["spoke_angle"] - trim
        if not (isfinite(upper_angle) and 0.0 <= upper_angle <= 180.0
                and isfinite(lower_angle) and 0.0 <= lower_angle <= 180.0):
            raise ValueError(
                f"--rest-trims value {trim:g} places a spoke outside the modelled 0-180 deg cosine branch"
            )
        trims.append(trim)

    grid_rows = []
    for shaft_off in offsets:
        for trim in trims:
            rest_angle = NOMINAL_SERVO_REST_ANGLE + trim
            upper, = sweep_rows(nominal, target_y, (shaft_off,), (0.0,), (0.0,), (1.0,), (trim,))
            lower, = sweep_rows(nominal, target_y, (shaft_off,), (0.0,), (0.0,), (1.0,), (-trim,))
            if not (isfinite(upper["rest_flat"]) and isfinite(upper["rest_tilt"])
                    and isfinite(lower["rest_flat"]) and isfinite(lower["rest_tilt"])):
                raise ValueError(
                    f"rest clearance overflows at shaft offset {shaft_off:g} and rest trim {trim:g}"
                )
            grid_rows.append((
                _fmt_signed(shaft_off),
                _fmt_signed(trim),
                _fmt_num(rest_angle),
                *(_fmt_num(row[key]) for row in (upper, lower)
                  for key in ("rest_flat", "rest_tilt", "touch_swing", "req_swing")),
            ))

    compensation_rows = []
    for shaft_off in offsets:
        untrimmed, = sweep_rows(nominal, target_y, (shaft_off,), (0.0,), (0.0,), (1.0,), (0.0,))
        untrimmed_req = untrimmed["req_swing"]
        if untrimmed_req is None:
            compensation_rows.append((_fmt_signed(shaft_off), "n/a", "n/a", "n/a", *(["n/a"] * 8)))
            continue
        trim_needed = swing - untrimmed_req
        if abs(trim_needed) < 5e-10:
            trim_needed = 0.0
        trimmed_rest = NOMINAL_SERVO_REST_ANGLE + trim_needed
        upper_angle = nominal["spoke_angle"] + trim_needed
        lower_angle = nominal["spoke_angle"] - trim_needed
        if (isfinite(trimmed_rest) and 0.0 <= trimmed_rest <= 180.0
                and isfinite(upper_angle) and 0.0 <= upper_angle <= 180.0
                and isfinite(lower_angle) and 0.0 <= lower_angle <= 180.0):
            upper_tr, = sweep_rows(nominal, target_y, (shaft_off,), (0.0,), (0.0,), (1.0,), (trim_needed,))
            lower_tr, = sweep_rows(nominal, target_y, (shaft_off,), (0.0,), (0.0,), (1.0,), (-trim_needed,))
            if not (isfinite(upper_tr["rest_flat"]) and isfinite(upper_tr["rest_tilt"])
                    and isfinite(lower_tr["rest_flat"]) and isfinite(lower_tr["rest_tilt"])):
                raise ValueError(f"rest clearance overflows at trimmed shaft offset {shaft_off:g}")
            compensation_rows.append((
                _fmt_signed(shaft_off),
                _fmt_num(untrimmed_req),
                _fmt_num(trim_needed),
                _fmt_num(trimmed_rest),
                *(_fmt_num(row[key]) for row in (upper_tr, lower_tr)
                  for key in ("rest_flat", "rest_tilt", "touch_swing", "req_swing")),
            ))
        else:
            compensation_rows.append((
                _fmt_signed(shaft_off), _fmt_num(untrimmed_req), "n/a", "n/a", *(["n/a"] * 8),
            ))

    cad_offset_note = (
        f" (deltas from CAD shaft_offset_y {nominal['shaft_offset_y']:g} mm)"
        if "shaft_offset_y" in nominal else ""
    )
    print("Combined servo rest-angle trim and shaft offset sensitivity at nominal geometry "
          "(descriptive analysis).")
    print("Shaft offsets (#207) and deliberate rest-angle trims around 90 deg (#448) are stated "
          "analysis inputs, not measurements.")
    print(f"Nominal configuration (0 mm shaft offset, 0 deg trim, {NOMINAL_SERVO_REST_ANGLE:g} deg "
          f"rest angle): shaft_y {nominal['shaft_y']:g} mm, spoke_angle {nominal['spoke_angle']:g} deg, "
          f"pad_radius {nominal['pad_radius']:g} mm, pad_r {nominal['pad_r']:g} mm, "
          f"felt {nominal['felt']:g} mm; zero foam and print offsets and nominal torque.")
    print(f"Shaft offset{cad_offset_note} shifts shaft_y toward the wall by +shaft_off "
          "(effective shaft_y = shaft_y - shaft_off) equally for both pads.")
    print("Positive trim increases the servo rest angle above 90 deg, adding trim to the upper "
          "spoke angle from -Y and subtracting trim from the lower spoke angle (moving the upper "
          "pad farther from the wall and the lower pad closer; negative trim swaps the pads, and "
          "the physical upper/lower direction depends on horn mounting).")
    print(f"First touch is at each pad's out-tilted half. Required swing targets {nominal_depth:.2f} mm "
          f"of press depth into the out-tilted half (zero-offset, zero-trim nominal depth at "
          f"{swing:g} deg swing), measured from the trimmed rest position toward the wall.")
    print("At 0 mm shaft offset the rows match --rest-trim-sweep (#448); at 0 deg trim both pads "
          "match the #207 --sweep shaft-offset slice (zero foam and print, nominal torque). "
          "At (0 mm, 0 deg) both pads match the existing nominal figures. "
          f"The existing firmware/docs tuning window is {TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg "
          "(not a new criterion or threshold).")
    print("Negative rest clearance or negative swing means the pad is already past that face or "
          "target at rest. n/a means the face or target is unreachable in this geometry.\n")
    pad_headers = tuple(
        f"{pad} {metric}" for pad in ("upper", "lower")
        for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)", "required swing (deg)")
    )
    print_table(("shaft_off (mm)", "trim (deg)", "rest angle (deg)") + pad_headers, grid_rows)
    print(f"\nRest-angle trim needed to return required swing to {swing:.2f} deg by shaft offset "
          "(offset grid corners and centre):")
    print(f"Trim needed equals {swing:.2f} deg minus the untrimmed required swing for the upper pad "
          "(bringing the upper pad back to the nominal reference swing while shifting the lower pad "
          "in the opposite direction; negating trim brings the lower pad to the reference swing and "
          "swaps upper/lower).")
    print("Because shaft offset moves both pads in the same direction while servo rest-angle trim "
          "moves the two spokes in opposite directions, no single rest-angle trim restores both "
          "pads simultaneously at a nonzero shaft offset.")
    print("n/a means the target is unreachable at that shaft offset or the required trim places "
          "the servo rest angle or a spoke outside the modelled 0-180 deg cosine branch.\n")
    print_table(
        ("shaft_off (mm)", "untrimmed swing (deg)", "trim needed (deg)", "rest angle (deg)")
        + pad_headers,
        compensation_rows,
    )


def print_spline_offset_sweep(nominal, swing, shaft_offsets):
    one_tooth = 360 / ASSUMED_SPLINE_TEETH
    target_y = front_y(nominal, swing)
    table_rows = []
    for shaft_off in shaft_offsets:
        closer, farther = sweep_rows(nominal, target_y, (shaft_off,), (0,), (0,), (1,),
                                      (-one_tooth, one_tooth))
        for teeth, upper, lower in ((-1, closer, farther), (1, farther, closer)):
            clearances_and_swings = tuple(_fmt_num(row[key]) for row in (upper, lower)
                                          for key in ("rest_flat", "rest_tilt", "req_swing"))
            table_rows.append((_fmt_signed(shaft_off), _fmt_signed(teeth), *clearances_and_swings))

    print("Two-spoke arm spline seating and shaft-offset sweep (descriptive analysis).")
    print(f"Analysis input: spline tooth count = {ASSUMED_SPLINE_TEETH} teeth assumed for the 9 g servo class. "
          f"One tooth = 360 / {ASSUMED_SPLINE_TEETH} = {one_tooth:g} deg.")
    print(f"Shaft offsets are deltas from the CAD value of {nominal['shaft_offset_y']:g} mm. "
          "Positive shaft offset moves the shaft toward the wall in the fixed cradle.")
    print("Positive seating offset rotates the upper pad farther from the wall at rest and the lower pad closer. "
          "Foam, print tolerance and torque stay nominal.")
    print(f"Both pads target {TILTED_FACE - target_y:.2f} mm of press depth into the out-tilted half "
          f"(nominal depth at {swing:g} deg swing).")
    print("Negative clearance places the pad past that face at rest. Required swing is measured from the seated "
          "rest position toward the wall. Negative swing means the pad is already past the target at rest. "
          "n/a means the target is unreachable.\n")
    print_table(("shaft_off (mm)", "seating offset (teeth)", "upper flat (mm)", "upper tilted (mm)",
                 "upper swing (deg)", "lower flat (mm)", "lower tilted (mm)", "lower swing (deg)"), table_rows)


def print_spline_teeth_sweep(nominal, swing, tooth_counts):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --spline-teeth-sweep")
    if not isfinite(nominal["shaft_y"]):
        raise ValueError("nominal shaft_y must be finite for --spline-teeth-sweep")
    if not isfinite(nominal["spoke_angle"]) or not 0.0 <= nominal["spoke_angle"] <= 180.0:
        raise ValueError("nominal spoke_angle must be finite and from 0 to 180 deg for --spline-teeth-sweep")
    if not isfinite(nominal["pad_r"]) or nominal["pad_r"] < 0:
        raise ValueError("nominal pad_r must be finite and >= 0 for --spline-teeth-sweep")
    if not isfinite(nominal["felt"]) or nominal["felt"] < 0:
        raise ValueError("nominal felt must be finite and >= 0 for --spline-teeth-sweep")
    if not isfinite(swing) or swing <= 0 or swing > nominal["spoke_angle"]:
        raise ValueError("--swing must be finite, > 0 and <= nominal spoke_angle for --spline-teeth-sweep")
    if not tooth_counts:
        raise ValueError("--spline-teeth must not be empty for --spline-teeth-sweep")

    target_y = front_y(nominal, swing)
    nominal_depth = TILTED_FACE - target_y
    if not isfinite(nominal_depth) or nominal_depth <= 0:
        raise ValueError("--swing must give positive nominal press depth for --spline-teeth-sweep")

    table_rows = []
    for teeth in tooth_counts:
        if not isinstance(teeth, int) or isinstance(teeth, bool) or teeth <= 0:
            raise ValueError(f"--spline-teeth value {teeth!r} must be a positive integer")
        try:
            one_tooth = 360.0 / teeth
        except OverflowError:
            raise ValueError(f"--spline-teeth value {teeth} overflows float conversion") from None
        if not isfinite(one_tooth) or one_tooth <= 0:
            raise ValueError(f"--spline-teeth value {teeth} gives non-positive angular step")
        closer_angle = nominal["spoke_angle"] - one_tooth
        farther_angle = nominal["spoke_angle"] + one_tooth
        if not (isfinite(closer_angle) and 0.0 <= closer_angle <= 180.0
                and isfinite(farther_angle) and 0.0 <= farther_angle <= 180.0):
            raise ValueError(
                f"--spline-teeth value {teeth} gives a one-tooth step ({one_tooth:.2f} deg) "
                "that places a spoke outside the modelled 0-180 deg cosine branch"
            )
        closer, farther = sweep_rows(nominal, target_y, (0.0,), (0.0,), (0.0,), (1.0,),
                                     (-one_tooth, one_tooth))
        if not (isfinite(closer["rest_flat"]) and isfinite(closer["rest_tilt"])
                and isfinite(farther["rest_flat"]) and isfinite(farther["rest_tilt"])):
            raise ValueError(f"rest clearance overflows at spline tooth count {teeth}")
        for offset, upper, lower in ((-1, closer, farther), (1, farther, closer)):
            table_rows.append((
                f"{teeth}",
                _fmt_num(one_tooth),
                _fmt_signed(offset),
                *(_fmt_num(row[key]) for row in (upper, lower)
                  for key in ("rest_flat", "rest_tilt", "touch_swing", "req_swing")),
            ))

    print("Horn spline tooth count sensitivity for a one-tooth seating error at nominal geometry "
          "(descriptive analysis).")
    print(f"Spline tooth counts are stated analysis inputs around the #266 {ASSUMED_SPLINE_TEETH}-tooth "
          f"9 g servo-class assumption (360 / {ASSUMED_SPLINE_TEETH} = {360 / ASSUMED_SPLINE_TEETH:g} deg), "
          "not measurements.")
    print(f"Nominal configuration: shaft_y {nominal['shaft_y']:g} mm, "
          f"spoke_angle {nominal['spoke_angle']:g} deg, pad_radius {nominal['pad_radius']:g} mm, "
          f"pad_r {nominal['pad_r']:g} mm, felt {nominal['felt']:g} mm; "
          "zero shaft, foam and print offsets and nominal torque.")
    print("Angular step per tooth is 360 / teeth. Positive seating offset (+1 tooth) rotates the "
          "upper pad farther from the wall at rest and the lower pad closer (adding one step to the "
          "upper spoke angle from -Y and subtracting one step from the lower spoke angle; -1 tooth "
          "swaps the upper and lower pads, and the physical upper/lower direction depends on horn mounting).")
    print(f"First touch is at each pad's out-tilted half. Required swing targets {nominal_depth:.2f} mm "
          f"of press depth into the out-tilted half (nominal zero-error depth at {swing:g} deg swing), "
          "measured from the seated rest position toward the wall.")
    print(f"At {ASSUMED_SPLINE_TEETH} teeth ({360 / ASSUMED_SPLINE_TEETH:.2f} deg per tooth), "
          "rest clearances and required swings match the #266 --spline-offset-sweep results at zero "
          f"shaft offset. The existing firmware/docs tuning window is "
          f"{TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg (not a new criterion or threshold).")
    print("Negative rest clearance or negative swing means the pad is already past that face or "
          "target at rest. n/a means the face or target is unreachable in this geometry.\n")
    headers = ("teeth", "step (deg)", "seating offset (teeth)") + tuple(
        f"{pad} {metric}" for pad in ("upper", "lower")
        for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)", "required swing (deg)")
    )
    print_table(headers, table_rows)


def swing_range(rows):
    reachable = [row["req_swing"] for row in rows if row["req_swing"] is not None]
    if not reachable:
        return "n/a"
    span = f"{_fmt_num(min(reachable))} to {_fmt_num(max(reachable))}"
    unreachable = len(rows) - len(reachable)
    if unreachable:
        span += f" ({unreachable}/{len(rows)} unreachable)"
    return span


def pad_tilt_edge_shift(pad_height, tilt):
    if not isfinite(pad_height) or pad_height <= 0:
        raise ValueError("pad_h must be finite and positive")
    return pad_height / 2 * tan(radians(tilt))


def print_pad_tilt_sweep(nominal, swing, shaft_offsets, foam_tapes, print_tols, torque_scales):
    pad_height = nominal["pad_h"]
    target_y = front_y(nominal, swing)
    table_rows = []
    for tilt in PAD_TILTS:
        edge_shift = pad_tilt_edge_shift(pad_height, tilt)
        offsets = (-edge_shift, edge_shift) if tilt else (0.0,)
        ranges = []
        for cancel_seating in (False, True):
            rows = []
            for offset in offsets:
                shifted = dict(nominal, shaft_y=nominal["shaft_y"] + offset)
                rows.extend(sweep_rows(shifted, target_y, shaft_offsets, foam_tapes,
                                       print_tols, torque_scales, cancel_seating=cancel_seating))
            ranges.append(swing_range(rows))
        table_rows.append((f"{tilt:g}", _fmt_num(edge_shift), *ranges))

    grid_size = len(shaft_offsets) * len(foam_tapes) * len(print_tols) * len(torque_scales)
    print("Wall bracket adhesive pad tilt and seating offset (descriptive analysis).")
    print(f"Tilt grid spans {PAD_TILTS[0]:g} to {PAD_TILTS[-1]:g} deg in {PAD_TILTS[1]:g} deg steps.")
    print(f"Each case uses the default {grid_size}-row grid at each sampled pad position with zero rest-angle offset.")
    print(f"Target press depth is {TILTED_FACE - target_y:.2f} mm into the out-tilted half "
          f"(nominal depth at {swing:g} deg swing).")
    print(f"Model: tilt across the {pad_height:g} mm CAD pad height adds z * tan(tilt) to effective shaft_y, "
          "where z is height from the pad center.")
    print("Without cancellation the residual is -shaft_off + foam + print + z * tan(tilt). "
          "Full seating cancellation removes -shaft_off + foam + print at the pad center.")
    print("The model applies an equivalent Y translation at each edge and holds the arm angles fixed. "
          "At zero tilt the edges coincide in offset.")
    print("Ranges use reachable edge samples. n/a means every sample is unreachable.\n")
    print_table(("tilt (deg)", "edge shift +/- (mm)", "swing without cancellation (deg)",
                 "swing with cancellation (deg)"), table_rows)


def print_seating_fraction_sweep(nominal, swing, shaft_offsets, foam_tapes, print_tols,
                                 torque_scales, fractions):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --seating-fraction-sweep")
    target_y = front_y(nominal, swing)
    grid_size = len(shaft_offsets) * len(foam_tapes) * len(print_tols) * len(torque_scales)
    table_rows = []
    for raw_frac in fractions:
        frac = 0.0 if raw_frac == 0 else raw_frac
        rows = sweep_rows(nominal, target_y, shaft_offsets, foam_tapes, print_tols, torque_scales,
                          cancel_fraction=frac)
        in_window = sum(1 for row in rows if row["in_tuned_range"])
        table_rows.append((
            f"{frac * 100:.12g}",
            swing_range(rows),
            f"{in_window}/{len(rows)} ({in_window / len(rows):.2%})",
        ))

    print("Bracket seating-cancellation fraction across the 81-row grid (descriptive analysis).")
    print("Cancellation fractions are stated analysis inputs, not measurements.")
    print(f"Each fraction evaluates the default {grid_size}-row #207 grid "
          f"(shaft_off {DEFAULT_SHAFT_OFFSETS} mm, foam {DEFAULT_FOAM_TAPES} mm, "
          f"print {DEFAULT_PRINT_TOLS} mm, torque {DEFAULT_TORQUE_SCALES}x) "
          "with zero rest-angle offset.")
    print(f"Target press depth is {TILTED_FACE - target_y:.2f} mm into the out-tilted half "
          f"(nominal depth at {swing:g} deg swing).")
    print("Model: each row's starting shaft displacement dx = -shaft_off + foam + print "
          "is reduced by the stated cancellation fraction f, leaving residual displacement "
          "(1 - f) * dx so effective shaft_y = shaft_y + (1 - f) * dx.")
    print("0% matches the unmitigated #207 baseline grid; 100% matches #216 full seating cancellation.")
    print(f"In-window counts use the existing {TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg "
          "firmware/docs tuning window before display rounding (not a new criterion or threshold).")
    print("Ranges use reachable rows. n/a means every row is unreachable.\n")
    print_table(("cancellation (%)", "required swing (deg)",
                 f"in {TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg window"), table_rows)


def print_tape_tolerance_sweep(nominal, swing, shaft_offsets, print_tols, torque_scales,
                               tape_thicknesses):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --tape-tolerance-sweep")
    if not isfinite(nominal["shaft_y"]):
        raise ValueError("nominal shaft_y must be finite for --tape-tolerance-sweep")
    target_y = front_y(nominal, swing)
    nominal_depth = TILTED_FACE - target_y
    if nominal_depth <= 0:
        raise ValueError("--swing must give positive nominal press depth for --tape-tolerance-sweep")
    grid_size = len(shaft_offsets) * len(print_tols) * len(torque_scales)
    table_rows = []
    for raw_thickness in tape_thicknesses:
        thickness = 0.0 if raw_thickness == 0 else raw_thickness
        if not isfinite(thickness) or thickness < 0:
            raise ValueError(
                f"--tape-thicknesses value {raw_thickness:g} must be finite and >= 0"
            )
        shaft_y = nominal["shaft_y"] + thickness
        if not isfinite(shaft_y):
            raise ValueError(f"shaft_y overflows at tape thickness {thickness:g}")
        nom_row, = sweep_rows(nominal, target_y, (0.0,), (thickness,), (0.0,), (1.0,))
        grid_rows = sweep_rows(nominal, target_y, shaft_offsets, (thickness,),
                               print_tols, torque_scales)
        in_window = sum(1 for row in grid_rows if row["in_tuned_range"])
        table_rows.append((
            f"{thickness:g}",
            *map(_fmt_num, (
                shaft_y,
                nom_row["rest_flat"],
                nom_row["rest_tilt"],
                nom_row["touch_swing"],
                nom_row["req_swing"],
            )),
            swing_range(grid_rows),
            f"{in_window}/{len(grid_rows)} ({in_window / len(grid_rows):.2%})",
        ))

    print("Adhesive tape thickness tolerance around the nominal 1 mm foam case (descriptive analysis).")
    print("Tape thicknesses are stated analysis inputs framed as a manufacturing tolerance band, "
          "not measurements, distinct from the #228 foam ageing axis.")
    print(f"Nominal CAD configuration (0 mm tape): shaft_y {nominal['shaft_y']:g} mm, "
          f"spoke_angle {nominal['spoke_angle']:g} deg, pad_radius {nominal['pad_radius']:g} mm, "
          f"pad_r {nominal['pad_r']:g} mm, felt {nominal['felt']:g} mm.")
    print("Model: each tape thickness shifts shaft_y away from the wall by +tape "
          "(effective shaft_y = shaft_y - shaft_off + tape + print).")
    print("Single-point columns (shaft_y, rest flat, rest tilted, first touch and required swing) "
          "hold shaft offset, print tolerance and rest-angle offset at zero with nominal torque.")
    print(f"Grid columns evaluate each fixed tape thickness across the {grid_size}-row #207 slice "
          f"(shaft_off {DEFAULT_SHAFT_OFFSETS} mm, print {DEFAULT_PRINT_TOLS} mm, "
          f"torque {DEFAULT_TORQUE_SCALES}x) with zero rest-angle offset.")
    print(f"First touch is at the out-tilted half. Required swing targets {nominal_depth:.2f} mm "
          f"of press depth into the out-tilted half (nominal 0 mm tape depth at {swing:g} deg swing).")
    print(f"At 1 mm tape and {TUNED_SWING_MIN:g} deg reference swing, single-point figures match "
          "the #228 assumed new 1.00 mm foam case and grid figures match the Option 1 1 mm foam slice.")
    print(f"In-window counts use the existing {TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg "
          "firmware/docs tuning window before display rounding (not a new criterion or threshold).")
    print("Negative swing means the pad is already past that position at rest. "
          "Grid ranges use reachable rows; n/a means unreachable in this geometry.\n")
    print_table((
        "tape (mm)", "shaft_y (mm)", "rest flat (mm)", "rest tilted (mm)",
        "first touch (deg)", "required swing (deg)", "grid swing (deg)",
        f"in {TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg window",
    ), table_rows)


def print_sweep(nominal, swing, shaft_offsets, foam_tapes, print_tols, torque_scales,
                rest_angle_offsets=(0.0,), show_rest=False):
    target_y = front_y(nominal, swing)
    target_depth = TILTED_FACE - target_y
    torque = TORQUE_KG_CM * G * 10
    rows = sweep_rows(nominal, target_y, shaft_offsets, foam_tapes, print_tols, torque_scales,
                      rest_angle_offsets)

    print("Two-spoke arm unit-variation parameter sweep, from the arm and bracket CAD.")
    print("Descriptive only: not a tolerance, acceptance criterion, fit claim or print approval.")
    print(f"Rocker faces from docs/LIGHT_SWITCH.md: flat {FLAT_FACE:g}, out-tilted half {TILTED_FACE:g}; felt {FELT:g}.")
    print("Nominal: "
          + ", ".join(f"{k} {nominal[k]:g}" for k in ("shaft_y", "shaft_offset_y", "spoke_angle", "pad_radius", "pad_r"))
          + f"; torque {TORQUE_KG_CM:g} kg cm ({torque:.0f} N mm) at scale 1.")
    print(f"Target press depth into out-tilted half: {target_depth:.2f} mm "
          f"(nominal depth at swing {swing:g} deg; target pad front Y = {target_y:.2f} mm).")
    print("Model: effective shaft_y = shaft_y - shaft_off + foam + print "
          "(fixed bracket cradle: +shaft_off moves shaft toward wall; +foam and +print move shaft away from wall).")
    if show_rest:
        print("Rest-angle model: effective spoke_angle = spoke_angle + rest_ang "
              "(positive moves the pads farther from the wall at rest and increases required swing 1:1).")
    print("Negative swing is a backward extrapolation: the pad is already past that face or target at rest. "
          "n/a means no angle places the pad at that face or target in this model.")
    print(f"in_11_15 marks required swing inside the existing {TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg "
          "firmware/docs tuning range before display rounding (not a new criterion or threshold).\n")

    headers = (
        "shaft_off (mm)",
        "foam (mm)",
        "print (mm)",
        "torque (x)",
    ) + (("rest_ang (deg)",) if show_rest else ()) + (
        "rest_flat (mm)",
        "rest_tilt (mm)",
        "touch (deg)",
        "req (deg)",
        "in_11_15",
        "wall_F (N)",
    )
    table_rows = []
    for row in rows:
        table_rows.append((
            _fmt_signed(row["shaft_offset"]),
            f"{0.0 if abs(row['foam_tape']) < 5e-10 else row['foam_tape']:g}",
            _fmt_signed(row["print_tol"]),
            f"{row['torque_scale']:g}",
        ) + ((_fmt_signed(row["rest_angle_offset"]),) if show_rest else ()) + (
            _fmt_num(row["rest_flat"]),
            _fmt_num(row["rest_tilt"]),
            _fmt_num(row["touch_swing"]),
            _fmt_num(row["req_swing"]),
            "yes" if row["in_tuned_range"] else "no",
            _fmt_num(row["wall_force"]),
        ))
    print_table(headers, table_rows)

    in_count = sum(1 for row in rows if row["in_tuned_range"])
    print(f"\nSummary: {in_count} / {len(rows)} combinations keep required swing inside "
          f"the existing {TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg tuning range.")
    print("Force note: wall_F is the tangential-force projection on the wall direction "
          "(T/R * sin phi) at the required swing, not the contact normal force.")
    print(f"  At nominal torque (scale 1), {discrepancy_note(nominal)}")
    print("\nMeasure the real servo, arm, felt, tape and mounting; this is not a measurement.")


def print_inverse_tuning(nominal, shaft_offsets, foam_tapes, print_tols, torque_scales):
    target_y = front_y(nominal, TUNED_SWING_MIN)
    grid = sweep_rows(nominal, target_y, shaft_offsets, foam_tapes, print_tols, torque_scales)
    nominal_rows = sweep_rows(nominal, target_y, (0,), (0,), (0,), (1,))
    cancelled_corners = sweep_rows(nominal, target_y,
                                   (shaft_offsets[0], shaft_offsets[-1]),
                                   (foam_tapes[0], foam_tapes[-1]),
                                   (print_tols[0], print_tols[-1]), (1,),
                                   cancel_seating=True)
    aged_foam = sweep_rows(nominal, target_y, (0,), (1, 0.5, 0.25), (0,), (1,))
    cases = (("Variation grid", grid), ("Nominal", nominal_rows),
             ("Full seating cancellation", cancelled_corners), ("Foam ageing", aged_foam))
    candidates = range(int(TUNED_SWING_MIN), int(TUNED_SWING_MAX) + 1)
    table_rows = []
    for case, rows in cases:
        for row in rows:
            touch, full_press = row["touch_swing"], row["req_swing"]
            deltas = [str(delta) for delta in candidates
                      if touch is not None and full_press is not None
                      and delta - touch >= 0 and delta - full_press >= 0]
            table_rows.append((case, _fmt_signed(row["shaft_offset"]), f"{row['foam_tape']:g}",
                               _fmt_signed(row["print_tol"]), f"{row['torque_scale']:g}",
                               ", ".join(deltas) or "none"))

    print("Inverse bench tuning margins (descriptive analysis).")
    print(f"Target press depth is {TILTED_FACE - target_y:.2f} mm into the out-tilted half "
          f"at the nominal {TUNED_SWING_MIN:g} deg swing. All cases use zero rest-angle offset.")
    print(f"Each row lists integer deltas from {TUNED_SWING_MIN:g} to {TUNED_SWING_MAX:g} deg "
          "with non-negative first-touch and full-press margins before rounding.")
    print("Full seating cancellation shows the original corner inputs before adjustment.\n")
    print_table(("Case", "shaft_off (mm)", "foam (mm)", "print (mm)", "torque (x)",
                 "LIGHT_PRESS_DELTA_DEG"), table_rows)


def print_felt_compression_sweep(nominal, swing):
    target_y = front_y(nominal, swing)
    table_rows = []
    for felt in (nominal["felt"], *COMPRESSED_FELT_THICKNESSES):
        varied = dict(nominal, felt=felt)
        row, = sweep_rows(varied, target_y, (0,), (0,), (0,), (1,))
        table_rows.append(tuple(map(_fmt_num, (
            felt, nominal["pad_r"] + felt, row["rest_flat"], row["rest_tilt"],
            row["touch_swing"], row["req_swing"], row["wall_force"],
        ))))

    print("Two-spoke arm pad felt compression at nominal geometry (descriptive analysis).")
    print("Felt thicknesses are analysis inputs, not measurements. Both pads use the same thickness.")
    print("Effective pad radius is the CAD pad disc radius plus felt thickness. "
          "The shaft position and spoke geometry are fixed.")
    print(f"First touch is at the out-tilted half. Required swing targets {TILTED_FACE - target_y:.2f} mm "
          f"of press depth (nominal felt at {swing:g} deg swing).")
    print("Wall force is the wall-directed tangential-force projection at the required swing "
          f"and nominal torque ({TORQUE_KG_CM:g} kg cm).")
    print("n/a means the face or target is unreachable in this geometry.\n")
    print_table(("felt (mm)", "effective pad radius (mm)", "rest flat (mm)", "rest tilted (mm)",
                 "first touch (deg)", "required swing (deg)", "wall force (N)"), table_rows)


def print_thickness_stack_sweep(nominal, swing, tape_thicknesses, felt_thicknesses):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --thickness-stack-sweep")
    if not isfinite(nominal["shaft_y"]):
        raise ValueError("nominal shaft_y must be finite for --thickness-stack-sweep")
    if not isfinite(nominal["pad_r"]) or nominal["pad_r"] < 0:
        raise ValueError("nominal pad_r must be finite and >= 0 for --thickness-stack-sweep")
    if not isfinite(nominal["felt"]) or nominal["felt"] < 0:
        raise ValueError("nominal felt must be finite and >= 0 for --thickness-stack-sweep")
    if not tape_thicknesses:
        raise ValueError("--tape-thicknesses must not be empty for --thickness-stack-sweep")
    if not felt_thicknesses:
        raise ValueError("--felt-thicknesses must not be empty for --thickness-stack-sweep")
    target_y = front_y(nominal, swing)
    nominal_depth = TILTED_FACE - target_y
    if not isfinite(nominal_depth) or nominal_depth <= 0:
        raise ValueError("--swing must give positive nominal press depth for --thickness-stack-sweep")

    tapes = []
    for raw_tape in tape_thicknesses:
        tape = 0.0 if raw_tape == 0 else raw_tape
        if not isfinite(tape) or tape < 0:
            raise ValueError(f"--tape-thicknesses value {raw_tape:g} must be finite and >= 0")
        if not isfinite(nominal["shaft_y"] + tape):
            raise ValueError(f"shaft_y overflows at tape thickness {tape:g}")
        tapes.append(tape)

    felts = []
    for raw_felt in felt_thicknesses:
        felt = 0.0 if raw_felt == 0 else raw_felt
        if not isfinite(felt) or felt < 0:
            raise ValueError(f"--felt-thicknesses value {raw_felt:g} must be finite and >= 0")
        if not isfinite(nominal["pad_r"] + felt):
            raise ValueError(f"effective pad radius overflows at felt thickness {felt:g}")
        felts.append(felt)

    grid = {}
    table_rows = []
    for tape in tapes:
        for felt in felts:
            net_shift = tape + (nominal["felt"] - felt)
            if not isfinite(net_shift):
                raise ValueError("combined tape and felt thicknesses overflow net shift")
            varied = dict(nominal, felt=felt)
            row, = sweep_rows(varied, target_y, (0.0,), (tape,), (0.0,), (1.0,))
            if not (isfinite(row["rest_flat"]) and isfinite(row["rest_tilt"])):
                raise ValueError("combined tape and felt thicknesses overflow rest clearance")
            grid[(tape, felt)] = row
            req_swing = row["req_swing"]
            swing_delta = req_swing - swing if req_swing is not None else None
            table_rows.append((
                f"{tape:g}",
                f"{felt:g}",
                *map(_fmt_num, (
                    net_shift,
                    row["rest_flat"],
                    row["rest_tilt"],
                    row["touch_swing"],
                    req_swing,
                    swing_delta,
                    row["wall_force"],
                )),
            ))

    fav_tape, adv_tape = min(tapes), max(tapes)
    fav_felt, adv_felt = max(felts), min(felts)
    r_fav = grid[(fav_tape, fav_felt)]
    r_tape = grid[(adv_tape, fav_felt)]
    r_felt = grid[(fav_tape, adv_felt)]
    r_adv = grid[(adv_tape, adv_felt)]
    tape_clr_delta = r_tape["rest_flat"] - r_fav["rest_flat"]
    felt_clr_delta = r_felt["rest_flat"] - r_fav["rest_flat"]
    comb_clr_delta = r_adv["rest_flat"] - r_fav["rest_flat"]
    if not (isfinite(tape_clr_delta) and isfinite(felt_clr_delta) and isfinite(comb_clr_delta)):
        raise ValueError("endpoint clearance difference overflows")
    req_fav, req_tape = r_fav["req_swing"], r_tape["req_swing"]
    req_felt, req_adv = r_felt["req_swing"], r_adv["req_swing"]
    tape_req_delta = req_tape - req_fav if req_tape is not None and req_fav is not None else None
    felt_req_delta = req_felt - req_fav if req_felt is not None and req_fav is not None else None
    comb_req_delta = req_adv - req_fav if req_adv is not None and req_fav is not None else None
    linear_req_sum = (tape_req_delta + felt_req_delta
                      if tape_req_delta is not None and felt_req_delta is not None else None)
    nonlinear_excess = (comb_req_delta - linear_req_sum
                        if comb_req_delta is not None and linear_req_sum is not None else None)

    print("Combined foam tape and pad felt thickness sensitivity at nominal arm geometry "
          "(descriptive analysis).")
    print("Tape and felt thicknesses are stated analysis inputs, not measurements.")
    print(f"Nominal CAD configuration (0 mm tape, {nominal['felt']:g} mm felt): "
          f"shaft_y {nominal['shaft_y']:g} mm, spoke_angle {nominal['spoke_angle']:g} deg, "
          f"pad_radius {nominal['pad_radius']:g} mm, pad_r {nominal['pad_r']:g} mm.")
    print("Foam tape under the bracket shifts shaft_y away from the wall by +tape (#228/#424); "
          f"pad felt compression reduces effective pad radius (pad_r + felt) by "
          f"{nominal['felt']:g} - felt (#261), also shifting the pad surface away from the wall.")
    print("In the combined model, both thickness changes add linearly to net clearance shift "
          f"(net shift = tape + ({nominal['felt']:g} - felt)). Required swing depends nonlinearly "
          "on net shift and becomes more sensitive near maximum reach (phi approaches zero).")
    print(f"First touch is at the out-tilted half. Required swing targets {nominal_depth:.2f} mm "
          f"of press depth into the out-tilted half (nominal 0 mm tape, {nominal['felt']:g} mm felt "
          f"depth at {swing:g} deg swing). Swing delta is relative to {swing:g} deg.")
    print(f"At 0 mm tape the rows match --felt-compression-sweep (#261); at {nominal['felt']:g} mm "
          "felt the rows match #228 foam ageing (0, 0.25, 0.5, 1 mm) and #424 tape tolerance "
          "(0.8, 0.9, 1, 1.1, 1.2 mm) single-point results.")
    print("Wall force is the wall-directed projection of the tangential pad force (T/R * sin phi) "
          f"at the required swing and nominal torque ({TORQUE_KG_CM:g} kg cm), "
          "not the contact normal force.")
    print(f"At nominal torque (scale 1), {discrepancy_note(nominal)}")
    print("Negative rest clearance or negative swing means the pad is already past that face or "
          "target at rest. n/a means the face or target is unreachable in this geometry.\n")
    print_table((
        "tape (mm)", "felt (mm)", "net shift (mm)", "rest flat (mm)", "rest tilted (mm)",
        "first touch (deg)", "required swing (deg)", "swing delta (deg)", "wall force (N)",
    ), table_rows)
    print("\nEndpoint stacking summary (favourable to adverse reach ends of the evaluated inputs):")
    print(f"  Favourable end (tape {fav_tape:g} mm, felt {fav_felt:g} mm): "
          f"rest flat {_fmt_num(r_fav['rest_flat'])} mm, "
          f"rest tilted {_fmt_num(r_fav['rest_tilt'])} mm, "
          f"required swing {_fmt_num(req_fav)} deg.")
    print(f"  Adverse end (tape {adv_tape:g} mm, felt {adv_felt:g} mm): "
          f"rest flat {_fmt_num(r_adv['rest_flat'])} mm, "
          f"rest tilted {_fmt_num(r_adv['rest_tilt'])} mm, "
          f"required swing {_fmt_num(req_adv)} deg.")
    print(f"  Rest clearance stacking: tape {_fmt_num(tape_clr_delta)} mm + "
          f"felt {_fmt_num(felt_clr_delta)} mm = combined {_fmt_num(comb_clr_delta)} mm "
          "(exact linear sum on both flat and out-tilted clearances).")
    print(f"  Required swing stacking: tape {_fmt_num(tape_req_delta)} deg + "
          f"felt {_fmt_num(felt_req_delta)} deg = linear sum {_fmt_num(linear_req_sum)} deg "
          f"vs combined {_fmt_num(comb_req_delta)} deg "
          f"(nonlinear stacking {_fmt_num(nonlinear_excess)} deg).")


def print_plate_protrusion_sweep(nominal, swing, plate_offsets):
    target_y = front_y(nominal, swing)
    # Both positive deltas reduce shaft-to-rocker spacing by the same amount.
    rows = sweep_rows(nominal, target_y, plate_offsets, (0,), (0,), (1,))
    table_rows = [
        (_fmt_signed(plate_offset), *(_fmt_num(row[key]) for key in
                                     ("rest_flat", "rest_tilt", "touch_swing", "req_swing")))
        for plate_offset, row in zip(plate_offsets, rows)
    ]

    print("Wall plate protrusion at nominal geometry (descriptive analysis).")
    print("Offsets are relative to the U0-measured plate face (about 6 mm proud of the wall).")
    print("The model assumes the rocker faces follow the plate. Positive protrusion moves the whole "
          "servo assembly toward the rocker in the nominal rocker frame.")
    print("A +1 mm plate offset has the same pad-to-rocker geometry as a +1 mm shaft-offset delta "
          "in the fixed cradle. All other inputs are nominal.")
    print(f"First touch is at the out-tilted half. Required swing targets {TILTED_FACE - target_y:.2f} mm "
          f"of press depth (nominal depth at {swing:g} deg swing).")
    print("Negative swing means the pad is already past that position at rest. "
          "n/a means the face or target is unreachable in this geometry.\n")
    print_table(("plate offset (mm)", "rest flat (mm)", "rest tilted (mm)",
                 "first touch (deg)", "required swing (deg)"), table_rows)


def print_bracket_creep_sweep(nominal, swing, months, drifts):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --bracket-creep-sweep")
    target_y = front_y(nominal, swing)
    target_depth = TILTED_FACE - target_y
    if target_depth <= 0:
        raise ValueError("--swing must give positive nominal press depth for --bracket-creep-sweep")

    nominal_touch = swing_for_front_y(nominal, TILTED_FACE)
    # Outward assembly drift reverses the plate-protrusion shift in the rocker frame.
    rows = sweep_rows(nominal, target_y, [-drift for drift in drifts], (0,), (0,), (1,))
    drift_cells = []
    for drift, row in zip(drifts, rows):
        touch, required = row["touch_swing"], row["req_swing"]
        growth = required - swing if required is not None else None
        touch_margin = swing - touch if touch is not None else None
        touch_change = nominal_touch - touch if nominal_touch is not None and touch is not None else None
        press_change = -growth if growth is not None else None
        drift_cells.append((f"{drift:g}", *map(_fmt_num, (
            touch, required, growth, touch_margin, touch_change, press_change,
        ))))

    print("Adhesive bracket creep at nominal geometry (descriptive analysis).")
    print("Elapsed months and outward drift are analysis inputs. Each drift is evaluated at each listed "
          "month independently, with no assumed time law.")
    print("Positive drift moves the whole assembly away from the wall, increasing shaft_y in the "
          "fixed rocker frame. A 1 mm drift is equivalent to a -1 mm plate-protrusion offset.")
    print(f"First touch is at the out-tilted half. Full press targets {target_depth:.2f} mm of depth, "
          f"the zero-drift depth at the {swing:g} deg reference swing.")
    print("Margins subtract the corresponding threshold swing from the reference swing. Growth and "
          "margin changes are relative to zero drift, where the full-press margin is zero.")
    print("Negative margins are shortfalls. n/a means the corresponding threshold is unreachable.\n")
    print_table(("elapsed (months)", "drift (mm)", "first touch (deg)", "required swing (deg)",
                 "required swing growth (deg)", "first-touch margin (deg)",
                 "first-touch margin change (deg)", "full-press margin change (deg)"),
                [(f"{month:g}", *cells) for month, cells in product(months, drift_cells)])


def print_plate_dome_sweep(nominal, dome_heights):
    rest_y = front_y(nominal)
    nominal_touch = swing_for_front_y(nominal, TILTED_FACE)
    table_rows = []
    for height in dome_heights:
        flat_y = FLAT_FACE + height
        tilted_y = TILTED_FACE + height
        touch = swing_for_front_y(nominal, tilted_y)
        flat_clearance = rest_y - flat_y
        tilted_clearance = rest_y - tilted_y
        clearance_change = 0.0 - height
        touch_cell = _fmt_num(touch)
        if touch is not None and nominal_touch is not None:
            touch_cell += f" ({touch - nominal_touch:+.2f})"
        # Each pad sees the same raised faces when its half rocks outward.
        pad_cells = (f"{flat_clearance:.2f} ({clearance_change:+.2f})",
                     f"{tilted_clearance:.2f} ({clearance_change:+.2f})", touch_cell)
        table_rows.append((f"{height:g}", *pad_cells, *pad_cells))

    print("Wall plate dome at nominal arm geometry (descriptive analysis).")
    print("Dome heights are analysis inputs for the outward rise at the rocker centre.")
    print("The model adds that rise to both nominal face positions for each pad, "
          "with the bracket and arm fixed. First touch uses each pad's out-tilted face.")
    print("Parentheses show changes from zero dome. Negative first-touch swing means "
          "the pad is already past the face at rest. n/a means there is no crossing "
          "in the modeled geometry.\n")
    headers = ("dome height (mm)",) + tuple(
        f"{pad} {metric}" for pad in ("upper", "lower")
        for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)")
    )
    print_table(headers, table_rows)


def print_rocker_pivot_offset_sweep(nominal, swing, pivot_offsets):
    rest_y = front_y(nominal)
    target_y = front_y(nominal, swing)
    pad_height = nominal["pad_radius"] * sin(radians(nominal["spoke_angle"]))
    # Use the nominal rise at rest pad height to estimate the local face slope.
    # Within the fixed-face model, a pivot shift changes the two lever arms oppositely.
    rise_per_mm = (TILTED_FACE - FLAT_FACE) / pad_height
    table_rows = []
    for offset in pivot_offsets:
        shift = offset * rise_per_mm
        row = [_fmt_signed(offset)]
        for face_shift in (-shift, shift):  # upper, lower
            tilted_y = TILTED_FACE + face_shift
            row.extend(map(_fmt_num, (
                rest_y - FLAT_FACE,
                rest_y - tilted_y,
                swing_for_front_y(nominal, tilted_y),
                swing_for_front_y(nominal, target_y + face_shift),
            )))
        table_rows.append(row)

    print("Rocker pivot offset at nominal arm geometry (descriptive analysis).")
    print("Pivot offsets are analysis inputs relative to the nominal rocker center. "
          "Positive moves the pivot toward the upper pad along the rocker face.")
    print(f"The model uses the nominal {TILTED_FACE - FLAT_FACE:g} mm rise at the "
          f"{pad_height:.2f} mm rest pad height to estimate a local slope. "
          "The flat face stays fixed and the out-tilted face shifts toward the wall "
          "for the upper pad and away for the lower pad as the offset increases.")
    print(f"First touch is at each pad's out-tilted face. Required swing targets "
          f"{TILTED_FACE - target_y:.2f} mm into that face (zero-offset depth at {swing:g} deg swing).")
    print("Negative swing means the pad is already past that position at rest. "
          "n/a means the face or target is unreachable in this model.\n")
    headers = ("pivot offset (mm)",) + tuple(
        f"{pad} {metric}" for pad in ("upper", "lower")
        for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)", "required swing (deg)")
    )
    print_table(headers, table_rows)


def print_vertical_offset_sweep(nominal, swing, vertical_offsets):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --vertical-offset-sweep")
    rest_y = front_y(nominal)
    target_y = front_y(nominal, swing)
    nominal_depth = TILTED_FACE - target_y
    if nominal_depth <= 0:
        raise ValueError("--swing must give positive nominal press depth for --vertical-offset-sweep")
    pad_height = nominal["pad_radius"] * sin(radians(nominal["spoke_angle"]))
    if not isfinite(pad_height) or pad_height <= 0:
        raise ValueError("nominal rest pad height must be finite and positive for --vertical-offset-sweep")
    # Use the nominal rise at rest pad height to estimate the local face slope.
    # Moving the servo centre vertically above rocker-centre height shifts the
    # upper pad farther from the pivot and the lower pad closer by the same amount
    # (opposite sign to moving the rocker pivot upward).
    rise_per_mm = (TILTED_FACE - FLAT_FACE) / pad_height
    table_rows = []
    for offset in vertical_offsets:
        shift = offset * rise_per_mm
        if not isfinite(shift):
            raise ValueError(f"--vertical-offsets value {offset:g} overflows face shift")
        row = [_fmt_signed(offset)]
        for face_shift in (shift, -shift):  # upper, lower
            tilted_y = TILTED_FACE + face_shift
            row.extend(map(_fmt_num, (
                rest_y - FLAT_FACE,
                rest_y - tilted_y,
                swing_for_front_y(nominal, tilted_y),
                swing_for_front_y(nominal, target_y + face_shift),
            )))
        table_rows.append(row)

    print("Vertical centre offset at nominal arm geometry (descriptive analysis).")
    print("Vertical offsets are analysis inputs, not measurements, relative to rocker-centre height. "
          "Positive places the servo centre above rocker-centre height; negative places it below.")
    print(f"The model uses the nominal {TILTED_FACE - FLAT_FACE:g} mm rise at the "
          f"{pad_height:.2f} mm rest pad height to estimate a local slope. "
          "The flat face stays fixed while a positive servo offset shifts the out-tilted face "
          "away from the wall for the upper pad and toward the wall for the lower pad "
          "(equivalent to an equal and opposite rocker pivot offset).")
    print(f"First touch is at each pad's out-tilted face. Required swing targets "
          f"{nominal_depth:.2f} mm into that face (zero-offset depth at {swing:g} deg swing).")
    print("Negative swing means the pad is already past that position at rest. "
          "n/a means the face or target is unreachable in this model.\n")
    headers = ("vertical offset (mm)",) + tuple(
        f"{pad} {metric}" for pad in ("upper", "lower")
        for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)", "required swing (deg)")
    )
    print_table(headers, table_rows)


def print_dome_vertical_sweep(nominal, swing, dome_heights, vertical_offsets):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --dome-vertical-sweep")
    rest_y = front_y(nominal)
    target_y = front_y(nominal, swing)
    nominal_depth = TILTED_FACE - target_y
    if nominal_depth <= 0:
        raise ValueError("--swing must give positive nominal press depth for --dome-vertical-sweep")
    pad_height = nominal["pad_radius"] * sin(radians(nominal["spoke_angle"]))
    if not isfinite(pad_height) or pad_height <= 0:
        raise ValueError("nominal rest pad height must be finite and positive for --dome-vertical-sweep")
    # Combine the #338 uniform outward dome rise with the #378 vertical-offset slope shift.
    # Because dome adds the same rise to both flat and out-tilted faces, the rocker tilt
    # rise (TILTED_FACE - FLAT_FACE) and local slope rise_per_mm are unchanged.
    rise_per_mm = (TILTED_FACE - FLAT_FACE) / pad_height
    table_rows = []
    for raw_height in dome_heights:
        height = 0.0 if raw_height == 0 else raw_height
        flat_y = FLAT_FACE + height
        rest_flat = rest_y - flat_y
        if not (isfinite(flat_y) and isfinite(rest_flat)):
            raise ValueError(f"--dome-heights value {height:g} overflows face position")
        for offset in vertical_offsets:
            shift = offset * rise_per_mm
            if not isfinite(shift):
                raise ValueError(f"--vertical-offsets value {offset:g} overflows face shift")
            row = [f"{height:g}", _fmt_signed(offset)]
            # Preserve the sign of near-zero clearances on the #338 edge.
            format_clearance = "{:.2f}".format if offset == 0 else _fmt_num
            for face_shift in (shift, -shift):  # upper, lower
                tilted_y = TILTED_FACE + height + face_shift
                pad_target_y = target_y + height + face_shift
                rest_tilted = rest_y - tilted_y
                if not (isfinite(tilted_y) and isfinite(pad_target_y) and isfinite(rest_tilted)):
                    raise ValueError("combined dome height and vertical offset overflow face position")
                row.extend((
                    format_clearance(rest_flat),
                    format_clearance(rest_tilted),
                    _fmt_num(swing_for_front_y(nominal, tilted_y)),
                    _fmt_num(swing_for_front_y(nominal, pad_target_y)),
                ))
            table_rows.append(row)

    print("Combined plate dome and vertical centre offset at nominal arm geometry (descriptive analysis).")
    print("Dome heights and vertical offsets are stated analysis inputs, not measurements.")
    print("Dome height adds an equal outward rise to each pad's flat and out-tilted faces "
          "with the bracket and arm fixed (#338).")
    print(f"Vertical offset is relative to rocker-centre height (positive places the servo centre above "
          f"rocker-centre height; negative places it below), using the nominal "
          f"{TILTED_FACE - FLAT_FACE:g} mm rise at the {pad_height:.2f} mm rest pad height to estimate "
          "a local slope (#378).")
    print("In the combined model, flat rest clearance depends only on dome height, while positive "
          "vertical offset shifts the out-tilted face away from the wall for the upper pad and toward "
          "the wall for the lower pad in addition to the dome rise.")
    print(f"First touch is at each pad's out-tilted face. Required swing targets {nominal_depth:.2f} mm "
          f"into that face (zero-dome, zero-offset depth at {swing:g} deg swing).")
    print("At zero dome height the rows match --vertical-offset-sweep (#378); at zero vertical offset "
          "the rest clearances and first-touch swings match --plate-dome-sweep (#338).")
    print("Negative rest clearance or negative swing means the pad is already past that face or target "
          "at rest. n/a means the face or target is unreachable in this model.\n")
    headers = ("dome height (mm)", "vertical offset (mm)") + tuple(
        f"{pad} {metric}" for pad in ("upper", "lower")
        for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)", "required swing (deg)")
    )
    print_table(headers, table_rows)


def combined_reach(nominal, target_y, shaft, foam, felt, tilt_edge, plate, rest,
                   horn_tol=0.0, tape_tol=0.0, *, cancel_seating=False, cancel_fraction=None):
    if cancel_fraction is not None:
        if cancel_seating:
            raise ValueError("cannot specify both cancel_seating and cancel_fraction")
        # Exactly 0 and 1 take the existing unmitigated and full-cancellation paths unchanged.
        if cancel_fraction == 0.0:
            cancel_fraction = None
        elif cancel_fraction == 1.0:
            cancel_fraction, cancel_seating = None, True
    edge_shift = pad_tilt_edge_shift(nominal["pad_h"], tilt_edge)
    pad_radius = nominal["pad_radius"] + horn_tol
    if not isfinite(pad_radius) or pad_radius <= 0:
        raise ValueError(f"effective pad_radius must be finite and positive (got {pad_radius:g})")
    if not isfinite(tape_tol):
        raise ValueError("tape thickness tolerance must be finite")
    varied = dict(
        nominal,
        shaft_y=nominal["shaft_y"] + edge_shift,
        pad_radius=pad_radius,
        felt=felt,
    )
    # Plate protrusion has the same effect on spacing as shaft offset.
    if cancel_seating or cancel_fraction is not None:
        # Apply plate protrusion outside the bracket displacement cancelled by #216.
        varied["shaft_y"] -= plate
    else:
        shaft += plate
    row, = sweep_rows(varied, target_y, (shaft,), (foam + tape_tol,), (0,), (1,), (rest,),
                      cancel_seating=cancel_seating, cancel_fraction=cancel_fraction)
    return row


def print_worst_corner(nominal, shaft_offsets, foam_tapes, plate_offsets, *, axis_ranking=False):
    swing = TUNED_SWING_MIN
    target_y = front_y(nominal, swing)
    tilt = max(PAD_TILTS)
    nominal_case = (0, 0, nominal["felt"], 0, 0, 0)
    adverse_case = (min(shaft_offsets), max(foam_tapes), min(COMPRESSED_FELT_THICKNESSES),
                    tilt, min(plate_offsets), max(SEATING_ERRORS))
    cases = (
        ("Nominal", nominal_case),
        ("Adverse", adverse_case),
        ("Favourable", (max(shaft_offsets), min(foam_tapes), nominal["felt"],
                        -tilt, max(plate_offsets), min(SEATING_ERRORS))),
    )

    def evaluate(shaft, foam, felt, tilt_edge, plate, rest):
        row = combined_reach(nominal, target_y, shaft, foam, felt, tilt_edge, plate, rest)
        return row["touch_swing"], row["req_swing"]

    columns = []
    for case, inputs in cases:
        shaft, foam, felt, tilt_edge, plate, rest = inputs
        touch, required = evaluate(*inputs)
        columns.append((case, _fmt_signed(shaft), f"{foam:g}", f"{felt:g}",
                        _fmt_signed(tilt_edge), _fmt_signed(plate), _fmt_signed(rest),
                        _fmt_num(touch), _fmt_num(required),
                        _fmt_num(swing - touch if touch is not None else None),
                        _fmt_num(swing - required if required is not None else None)))

    print("Two-spoke arm worst-case corner summary (descriptive analysis).")
    print("Corners use studied endpoints for reach. Positive rest-angle error moves the upper pad away "
          "from the wall; the lower pad has the opposite sign for the same seating error.")
    print("The pad tilt sign selects the edge: positive adds to shaft distance, negative subtracts. "
          "There is no seating cancellation; print offset and torque are nominal.")
    print(f"First touch is at the out-tilted half. Full press targets {TILTED_FACE - target_y:.2f} mm "
          f"of depth, the nominal depth at {swing:g} deg.")
    print(f"Margins subtract the threshold swing from {swing:g} deg; negative margins are shortfalls. "
          "Negative threshold swing means the pad is already past that threshold at rest. "
          "n/a means the threshold is unreachable.\n")
    axes = ("Shaft offset (mm)", "Foam thickness (mm)", "Remaining felt (mm)",
            "Pad tilt edge (deg)", "Plate protrusion offset (mm)", "Upper rest-angle error (deg)")
    labels = ("Case", *axes,
              "First-touch swing (deg)", "Required swing (deg)",
              "First-touch margin (deg)", "Full-press margin (deg)")
    headers, *table_rows = zip(labels, *columns)
    print_table(headers, table_rows)

    if axis_ranking:
        _, nominal_required = evaluate(*nominal_case)
        contributions = []
        for index, axis in enumerate(axes):
            inputs = list(nominal_case)
            inputs[index] = adverse_case[index]
            _, required = evaluate(*inputs)
            loss = (required - nominal_required
                    if required is not None and nominal_required is not None else None)
            contributions.append((loss, (axis, table_rows[index][1], table_rows[index][2],
                                         _fmt_num(required), _fmt_num(loss))))
        contributions.sort(key=lambda item: item[0] if item[0] is not None else float("-inf"),
                           reverse=True)
        print("\nPer-axis contribution ranking (descriptive analysis).")
        print("Each row moves one axis to its adverse endpoint with all other inputs nominal.")
        print("Full-press margin loss equals the increase in required swing from nominal. "
              "The model can give a different loss when axes vary together.\n")
        print_table(("Axis", "Nominal", "Adverse", "Required swing (deg)",
                     "Full-press margin loss (deg)"), [row for _, row in contributions])


def monte_carlo_summary_stats(swings):
    reachable = [swing for swing in swings if swing is not None]
    in_window = sum(map(in_tuned_range, reachable))
    draws = len(swings)

    summary = (None,) * 5
    if len(reachable) >= 2:
        summary = (min(reachable), *quantiles(reachable, method="inclusive"), max(reachable))
    elif reachable:
        summary = (reachable[0],) * 5
    return in_window, draws - len(reachable), summary


def print_monte_carlo_summary(swings):
    draws = len(swings)
    in_window, unreachable, summary = monte_carlo_summary_stats(swings)

    print(f"Inside the {TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg tuning window: "
          f"{in_window}/{draws} draws ({in_window / draws:.2%}).")
    print(f"Unreachable target: {unreachable}/{draws} draws.")
    print("Required swing (deg) across reachable draws, with linearly interpolated quartiles:")
    print_table(("Min", "Q1", "Median", "Q3", "Max"), [tuple(map(_fmt_num, summary))])


def _fmt_bound(value):
    return f"{0.0 if value == 0 else value:g}"


def monte_carlo_draws(axes, *, shaft_tilt_corr=0.0, extra_axes=()):
    rng = Random(MONTE_CARLO_SEED)
    if shaft_tilt_corr == 0.0:
        draws = [[rng.uniform(low, high) for _, low, high in axes]
                 for _ in range(MONTE_CARLO_DRAWS)]
    else:
        shaft_low, shaft_high = axes[0][1], axes[0][2]
        tilt_low, tilt_high = axes[3][1], axes[3][2]
        shaft_span = shaft_high - shaft_low
        tilt_span = tilt_high - tilt_low
        # Gaussian copula parameter matching Pearson/Spearman correlation on uniform marginals.
        rho_g = 2.0 * sin(pi * shaft_tilt_corr / 6.0)
        scale = sqrt(max(0.0, 1.0 - rho_g * rho_g))
        draws = []
        for _ in range(MONTE_CARLO_DRAWS):
            inputs = [rng.uniform(low, high) for _, low, high in axes]
            if shaft_span > 0 and tilt_span > 0:
                u_shaft = (inputs[0] - shaft_low) / shaft_span
                u_tilt = (inputs[3] - tilt_low) / tilt_span
                if shaft_tilt_corr == 1.0:
                    v_shaft = u_tilt
                elif shaft_tilt_corr == -1.0:
                    v_shaft = 1.0 - u_tilt
                else:
                    u_shaft = min(max(u_shaft, 1e-15), 1.0 - 1e-15)
                    u_tilt = min(max(u_tilt, 1e-15), 1.0 - 1e-15)
                    z_tilt = _STANDARD_NORMAL.inv_cdf(u_tilt)
                    z_shaft = _STANDARD_NORMAL.inv_cdf(u_shaft)
                    v_shaft = _STANDARD_NORMAL.cdf(rho_g * z_tilt + scale * z_shaft)
                inputs[0] = shaft_low + shaft_span * v_shaft
            draws.append(inputs)
    if extra_axes:
        for inputs in draws:
            inputs.extend(rng.uniform(low, high) for _, low, high in extra_axes)
    return draws


def print_rest_trim_mitigation(nominal, axes, target_y, trim_offsets, baseline, mitigated):
    if not trim_offsets:
        raise ValueError("--rest-trims must not be empty for --rest-trim-mitigation")
    for trim in trim_offsets:
        if not isfinite(trim):
            raise ValueError(f"--rest-trims value {trim:g} must be finite")
        if not 0.0 <= NOMINAL_SERVO_REST_ANGLE + trim <= 180.0:
            raise ValueError(f"--rest-trims value {trim:g} gives a servo rest angle outside 0-180 deg")
    trim_low, trim_high = min(trim_offsets), max(trim_offsets)
    trim_axis = (("Rest-angle trim (deg)", trim_low, trim_high),)
    trimmed, trimmed_cancel = [], []
    for inputs in monte_carlo_draws(axes, extra_axes=trim_axis):
        *base, trim = inputs
        base[5] += trim
        for cancel_seating, swings in ((False, trimmed), (True, trimmed_cancel)):
            swings.append(combined_reach(nominal, target_y, *base,
                                         cancel_seating=cancel_seating)["req_swing"])

    print("\nRest-angle trim mitigation Monte Carlo reach (descriptive analysis).")
    print("The deliberate servo rest-angle trim (#448) is drawn uniformly within the stated range "
          f"{_fmt_bound(trim_low)} to {_fmt_bound(trim_high)} deg (the min and max of --rest-trims; "
          f"default {DEFAULT_REST_TRIMS}). The range is an analysis input, not a recommended setting.")
    print(f"Seed {MONTE_CARLO_SEED}, {MONTE_CARLO_DRAWS} draws using the same six-axis base uniform "
          "draws above plus one independent uniform trim draw per draw (drawn after the base draws, "
          "so the unmitigated and seating cancellation results above are unchanged).")
    print("Positive trim adds to the upper spoke angle from -Y, so the trim adds to the upper "
          "rest-angle error; the lower spoke moves in the opposite direction and is not drawn "
          "separately, so this view reports the upper pad as in the results above. A trim range "
          "of 0 to 0 deg reproduces the unmitigated and seating cancellation results above exactly.")
    print(f"Target press depth is {TILTED_FACE - target_y:.2f} mm into the out-tilted half "
          f"(nominal depth at {TUNED_SWING_MIN:g} deg swing).")
    print("\nUnmitigated draws with rest-angle trim:")
    print_monte_carlo_summary(trimmed)
    print("\nSeating cancellation (#216) draws with rest-angle trim:")
    print_monte_carlo_summary(trimmed_cancel)


def print_mc_axis_ranking(nominal, axes, target_y, nominal_inputs, draws):
    """Rank axes by how much of the required-swing spread disappears when held nominal."""
    def spread(swings):
        reachable = [swing for swing in swings if swing is not None]
        if len(reachable) < 2:
            return None, None
        q1, _, q3 = quantiles(reachable, method="inclusive")
        return q3 - q1, pstdev(reachable)

    print("\nMonte Carlo per-axis contribution ranking (descriptive analysis).")
    print(f"Seed {MONTE_CARLO_SEED}, {MONTE_CARLO_DRAWS} draws. Each row re-runs the same seeded "
          "base draws with one axis held at its nominal value and all other axes still drawn, "
          "then compares the required-swing spread (reachable draws) with the all-axes-drawn "
          "spread above. Spread is the interquartile range (IQR) and the population standard "
          "deviation (SD).")
    print("Nominal values: " + ", ".join(
        f"{label} = {_fmt_bound(value)}" for (label, _, _), value in zip(axes, nominal_inputs)) + ".")
    print("Reduction is the spread removed by holding the axis nominal; the share column is the "
          "SD reduction divided by the sum of the positive SD reductions. Held-axis reductions need "
          "not sum to the full spread because axes interact. n/a means too few reachable draws.")
    for title, cancel in (("Unmitigated", False), ("Seating cancellation (#216)", True)):
        def required(inputs):
            return combined_reach(nominal, target_y, *inputs, cancel_seating=cancel)["req_swing"]

        base_iqr, base_sd = spread([required(inputs) for inputs in draws])
        entries = []
        for index, (label, _, _) in enumerate(axes):
            held = []
            for inputs in draws:
                inputs = list(inputs)
                inputs[index] = nominal_inputs[index]
                held.append(required(inputs))
            iqr, sd = spread(held)
            reduction = base_sd - sd if sd is not None and base_sd is not None else None
            iqr_reduction = base_iqr - iqr if iqr is not None and base_iqr is not None else None
            entries.append((label, iqr, sd, iqr_reduction, reduction))
        total = sum(e[4] for e in entries if e[4] is not None and e[4] > 0)
        entries.sort(key=lambda e: e[4] if e[4] is not None else float("-inf"), reverse=True)
        print(f"\n{title} (all axes drawn: IQR {_fmt_num(base_iqr)} deg, SD {_fmt_num(base_sd)} deg):")
        print_table(
            ("Rank", "Axis held nominal", "IQR (deg)", "SD (deg)", "IQR reduction (deg)",
             "SD reduction (deg)", "SD reduction share"),
            [(str(rank), label, _fmt_num(iqr), _fmt_num(sd), _fmt_num(iqr_red), _fmt_num(red),
              f"{max(red, 0.0) / total:.1%}" if red is not None and total > 0 else "n/a")
             for rank, (label, iqr, sd, iqr_red, red) in enumerate(entries, 1)])


def print_mc_cancel_fraction(nominal, axes, target_y, base_draws, fraction_range):
    """Compare fixed seating-cancellation fractions with a per-unit uniform fraction draw."""
    low, high = fraction_range
    fraction_axis = (("Seating-cancellation fraction (%)", low, high),)
    fixed_fractions = [float(item) for item in DEFAULT_SEATING_FRACTIONS.split(",")]
    rows = []
    for frac in fixed_fractions:
        swings = [combined_reach(nominal, target_y, *inputs, cancel_fraction=frac)["req_swing"]
                  for inputs in base_draws]
        rows.append((f"fixed {frac * 100:.12g}%", swings))
    per_unit = []
    for inputs in monte_carlo_draws(axes, extra_axes=fraction_axis):
        *base, percent = inputs
        frac = min(max(percent / 100.0, 0.0), 1.0)
        per_unit.append(combined_reach(nominal, target_y, *base, cancel_fraction=frac)["req_swing"])
    rows.append((f"per unit, uniform {_fmt_bound(low)}-{_fmt_bound(high)}%", per_unit))

    table_rows = []
    for label, swings in rows:
        in_window, unreachable, summary = monte_carlo_summary_stats(swings)
        table_rows.append((label, f"{in_window}/{len(swings)} ({in_window / len(swings):.2%})",
                           f"{unreachable}/{len(swings)}", *map(_fmt_num, summary)))

    print("\nPer-unit seating-cancellation fraction Monte Carlo reach (descriptive analysis).")
    print("Each draw also draws a bracket seating-cancellation fraction (#216 model) uniformly "
          f"within the stated range {_fmt_bound(low)} to {_fmt_bound(high)} percent "
          "(--cancel-fraction-range; default 0,100). The range is an analysis input, not a "
          "measurement or a recommended setting.")
    print(f"Seed {MONTE_CARLO_SEED}, {MONTE_CARLO_DRAWS} draws using the same six-axis base uniform "
          "draws above plus one independent uniform fraction draw per draw (drawn after the base "
          "draws, so the unmitigated and seating cancellation results above are unchanged).")
    print("A fraction f leaves residual bracket displacement (1 - f) * (-shaft offset + foam "
          "thickness) as in --seating-fraction-sweep; plate protrusion is never cancelled. The "
          "fixed rows reuse the base draws; a range of 0 to 0 percent reproduces the unmitigated "
          "results and 100 to 100 percent reproduces the full seating cancellation results above exactly.")
    print(f"Target press depth is {TILTED_FACE - target_y:.2f} mm into the out-tilted half "
          f"(nominal depth at {TUNED_SWING_MIN:g} deg swing); required swing (deg) uses linearly "
          "interpolated quartiles across reachable draws:")
    print_table(
        ("Cancellation fraction", f"In {TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg window",
         "Unreachable", "Min", "Q1", "Median", "Q3", "Max"),
        table_rows,
    )


MC_TUNING_DELTAS = tuple(range(int(TUNED_SWING_MIN), int(TUNED_SWING_MAX) + 1))


def delta_coverage(swings, deltas=MC_TUNING_DELTAS):
    """Count draws whose required swing is at or below each delta (unreachable never counts)."""
    return [sum(1 for swing in swings if swing is not None and swing <= delta + SWING_EPS)
            for delta in deltas]


def print_mc_delta_fractions(baseline, mitigated):
    """Report the cumulative fraction of the existing draws covered by each integer tuning delta."""
    draws = len(baseline)
    columns = [delta_coverage(swings) for swings in (baseline, mitigated)]
    rows = [(f"{delta:g}", *(f"{col[i]}/{draws} ({col[i] / draws:.2%})" for col in columns))
            for i, delta in enumerate(MC_TUNING_DELTAS)]
    print("\nTuning delta coverage Monte Carlo (descriptive analysis).")
    print(f"For each integer tuning delta from {MC_TUNING_DELTAS[0]:g} to {MC_TUNING_DELTAS[-1]:g} "
          "deg, the fraction of the same seeded draws above whose required swing is at or below "
          "that delta; unreachable draws are never covered and count in the denominator. The "
          "fractions are cumulative and consistent with the quartiles reported above (at least "
          "50% of reachable draws are at or below the reported median). No new random draws are "
          "taken, so the existing outputs are unchanged. The deltas are analysis inputs, not a "
          "measurement or a recommended setting.")
    print(f"Seed {MONTE_CARLO_SEED}, {MONTE_CARLO_DRAWS} draws.")
    print_table(("Tuning delta (deg)", "Unmitigated covered", "Full seating cancellation covered"),
                rows)


def print_monte_carlo(nominal, shaft_offsets, foam_tapes, plate_offsets, *,
                      correlations=None, horn_tolerances=None, tape_thicknesses=None,
                      trim_offsets=None, axis_ranking=False, cancel_fraction_range=None,
                      delta_fractions=False):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --monte-carlo")
    if not isfinite(nominal["shaft_y"]):
        raise ValueError("nominal shaft_y must be finite for --monte-carlo")
    include_tolerances = horn_tolerances is not None or tape_thicknesses is not None
    extra_axes = ()
    if include_tolerances:
        if horn_tolerances is None:
            horn_tolerances = (0.0,)
        if tape_thicknesses is None:
            tape_thicknesses = (NOMINAL_TAPE_THICKNESS,)
        if not horn_tolerances:
            raise ValueError("--horn-tolerances must not be empty for --monte-carlo")
        if not tape_thicknesses:
            raise ValueError("--tape-thicknesses must not be empty for --monte-carlo")
        for tol in horn_tolerances:
            if not isfinite(tol):
                raise ValueError(f"--horn-tolerances value {tol:g} must be finite")
            radius = nominal["pad_radius"] + tol
            if not isfinite(radius) or radius <= 0:
                raise ValueError(
                    f"--horn-tolerances value {tol:g} gives non-positive or non-finite effective radius"
                )
        for thickness in tape_thicknesses:
            if not isfinite(thickness) or thickness < 0:
                raise ValueError(
                    f"--tape-thicknesses value {thickness:g} must be finite and >= 0"
                )
            if not isfinite(nominal["shaft_y"] + (thickness - NOMINAL_TAPE_THICKNESS)):
                raise ValueError(f"shaft_y overflows at tape thickness {thickness:g}")
        extra_axes = (
            ("Horn length tolerance (mm)", min(horn_tolerances), max(horn_tolerances)),
            ("Adhesive tape thickness (mm)", min(tape_thicknesses), max(tape_thicknesses)),
        )
    target_y = front_y(nominal, TUNED_SWING_MIN)
    tilt = max(PAD_TILTS)
    axes = (
        ("Shaft offset (mm)", min(shaft_offsets), max(shaft_offsets)),
        ("Foam thickness (mm)", min(foam_tapes), max(foam_tapes)),
        ("Remaining felt after compression (mm)", min(COMPRESSED_FELT_THICKNESSES), nominal["felt"]),
        ("Pad tilt edge (deg)", -tilt, tilt),
        ("Plate protrusion offset (mm)", min(plate_offsets), max(plate_offsets)),
        ("Upper rest-angle error (deg)", min(SEATING_ERRORS), max(SEATING_ERRORS)),
    )
    baseline, mitigated = [], []
    base_draws = monte_carlo_draws(axes)
    for inputs in base_draws:
        for cancel_seating, swings in ((False, baseline), (True, mitigated)):
            row = combined_reach(nominal, target_y, *inputs, cancel_seating=cancel_seating)
            swings.append(row["req_swing"])

    print("Two-spoke arm Monte Carlo reach (descriptive analysis).")
    print(f"Seed {MONTE_CARLO_SEED}, {MONTE_CARLO_DRAWS} draws. "
          "Each draw combines independent uniform samples across all six axes.")
    print("Analysis inputs from the existing studies:")
    print_table(("Axis", "Minimum", "Maximum"),
                [(label, f"{low:g}", f"{high:g}") for label, low, high in axes])
    print("\nPositive pad tilt edge adds to shaft distance. Print offset and torque are nominal; "
          "the model uses no seating cancellation.")
    print(f"Target press depth is {TILTED_FACE - target_y:.2f} mm into the out-tilted half "
          f"(nominal depth at {TUNED_SWING_MIN:g} deg swing).")
    print_monte_carlo_summary(baseline)

    print("\nMitigated Monte Carlo reach with #216 bracket seating cancellation (same draws).")
    print("Full seating cancellation removes the shaft offset and foam thickness displacement "
          "at the bracket center, with nominal print offset. Felt compression, pad tilt, "
          "plate protrusion and rest-angle error still contribute to required swing.")
    print_monte_carlo_summary(mitigated)

    if trim_offsets is not None:
        print_rest_trim_mitigation(nominal, axes, target_y, trim_offsets, baseline, mitigated)

    if axis_ranking:
        print_mc_axis_ranking(nominal, axes, target_y,
                              (0, 0, nominal["felt"], 0, 0, 0), base_draws)

    if cancel_fraction_range is not None:
        print_mc_cancel_fraction(nominal, axes, target_y, base_draws, cancel_fraction_range)

    if delta_fractions:
        print_mc_delta_fractions(baseline, mitigated)

    if correlations is not None:
        table_rows = []
        for raw_corr in correlations:
            corr = 0.0 if raw_corr == 0 else raw_corr
            swings = [
                combined_reach(nominal, target_y, *inputs, cancel_seating=False)["req_swing"]
                for inputs in monte_carlo_draws(axes, shaft_tilt_corr=corr)
            ]
            draws = len(swings)
            in_window, unreachable, summary = monte_carlo_summary_stats(swings)
            table_rows.append((
                str(corr).removesuffix(".0"),
                f"{in_window}/{draws} ({in_window / draws:.2%})",
                f"{unreachable}/{draws}",
                *map(_fmt_num, summary),
            ))

        print("\nCorrelated Monte Carlo reach: shaft offset vs pad tilt edge (descriptive analysis).")
        print("Stated correlations are illustrative analysis inputs, not measurements.")
        print(f"Seed {MONTE_CARLO_SEED}, {MONTE_CARLO_DRAWS} draws per correlation using the same "
              "base uniform draws as the independent case above.")
        print("Shaft offset and pad tilt edge keep their uniform marginals via a Gaussian copula; "
              "the other four axes stay independent.")
        print("Correlation 0 uses the base draws unchanged and reproduces the independent case exactly.")
        print("Positive correlation pairs positive shaft offset (toward the wall) with positive pad "
              "tilt edge (away from the wall), partially cancelling their wall-normal shifts; "
              "negative correlation pairs them in the reinforcing direction.")
        print("Under #216 full seating cancellation, shaft offset is removed at the bracket center, "
              "so the mitigated distribution above is unchanged across stated shaft-tilt correlations.")
        print(f"Target press depth is {TILTED_FACE - target_y:.2f} mm into the out-tilted half "
              f"(nominal depth at {TUNED_SWING_MIN:g} deg swing); required swing (deg) uses linearly "
              "interpolated quartiles across reachable draws:")
        print_table(
            ("Correlation (input)", f"In {TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg window",
             "Unreachable", "Min", "Q1", "Median", "Q3", "Max"),
            table_rows,
        )

    if not include_tolerances:
        return

    extended_axes = axes + extra_axes
    ext_baseline, ext_mitigated = [], []
    for inputs in monte_carlo_draws(axes, extra_axes=extra_axes):
        shaft, foam, felt, tilt_edge, plate, rest, horn_tol, tape = inputs
        tape_tol = tape - NOMINAL_TAPE_THICKNESS
        for cancel_seating, swings in ((False, ext_baseline), (True, ext_mitigated)):
            row = combined_reach(
                nominal, target_y, shaft, foam, felt, tilt_edge, plate, rest,
                horn_tol, tape_tol, cancel_seating=cancel_seating,
            )
            swings.append(row["req_swing"])

    print("\nExtended Monte Carlo reach with horn length (#416) and tape thickness (#424) tolerances "
          "(descriptive analysis).")
    print("Horn length and adhesive tape thickness ranges are stated analysis inputs, not measurements.")
    print(f"Seed {MONTE_CARLO_SEED}, {MONTE_CARLO_DRAWS} draws using the same six-axis base uniform "
          "draws above plus independent uniform draws for the two tolerance axes.")
    print("Analysis inputs across all eight axes:")
    print_table(("Axis", "Minimum", "Maximum"),
                [(label, _fmt_bound(low), _fmt_bound(high)) for label, low, high in extended_axes])
    print(f"\nHorn length tolerance shifts effective pad_radius around nominal {nominal['pad_radius']:g} mm "
          "for both spokes (#416). Adhesive tape thickness contributes its deviation from the nominal "
          f"{NOMINAL_TAPE_THICKNESS:g} mm foam tape case (tape - {NOMINAL_TAPE_THICKNESS:g} mm) to shaft_y "
          "alongside the foam axis (#424). Holding horn length tolerance at 0 mm and tape thickness at "
          f"{NOMINAL_TAPE_THICKNESS:g} mm reproduces the six-axis distribution above.")
    print("Positive pad tilt edge adds to shaft distance. Print offset and torque are nominal; "
          "the model uses no seating cancellation.")
    print(f"Target press depth is {TILTED_FACE - target_y:.2f} mm into the out-tilted half "
          f"(nominal depth at {TUNED_SWING_MIN:g} deg swing).")
    print_monte_carlo_summary(ext_baseline)

    print("\nMitigated extended Monte Carlo reach with #216 bracket seating cancellation (same draws).")
    print("Full seating cancellation removes the shaft offset, foam thickness and adhesive tape thickness "
          "tolerance displacement at the bracket center, with nominal print offset. Felt compression, "
          "pad tilt, plate protrusion, rest-angle error and horn length tolerance still contribute to "
          "required swing.")
    print_monte_carlo_summary(ext_mitigated)

    if correlations is None:
        return

    ext_corr_rows = []
    for raw_corr in correlations:
        corr = 0.0 if raw_corr == 0 else raw_corr
        swings = [
            combined_reach(
                nominal, target_y, shaft, foam, felt, tilt_edge, plate, rest,
                horn_tol, tape - NOMINAL_TAPE_THICKNESS, cancel_seating=False,
            )["req_swing"]
            for shaft, foam, felt, tilt_edge, plate, rest, horn_tol, tape in monte_carlo_draws(
                axes, shaft_tilt_corr=corr, extra_axes=extra_axes,
            )
        ]
        draws = len(swings)
        in_window, unreachable, summary = monte_carlo_summary_stats(swings)
        ext_corr_rows.append((
            str(corr).removesuffix(".0"),
            f"{in_window}/{draws} ({in_window / draws:.2%})",
            f"{unreachable}/{draws}",
            *map(_fmt_num, summary),
        ))

    print("\nCorrelated extended Monte Carlo reach: shaft offset vs pad tilt edge "
          "(descriptive analysis).")
    print("Stated correlations are illustrative analysis inputs, not measurements.")
    print(f"Seed {MONTE_CARLO_SEED}, {MONTE_CARLO_DRAWS} draws per correlation using the same "
          "eight-axis base draws above (Gaussian copula on shaft offset and pad tilt edge; "
          "the other six axes stay independent).")
    print("Correlation 0 uses the base draws unchanged and reproduces the extended independent "
          "case above exactly.")
    print("Under #216 full seating cancellation, shaft offset is removed at the bracket center, "
          "so the mitigated extended distribution above is unchanged across stated shaft-tilt "
          "correlations.")
    print(f"Target press depth is {TILTED_FACE - target_y:.2f} mm into the out-tilted half "
          f"(nominal depth at {TUNED_SWING_MIN:g} deg swing); required swing (deg) uses linearly "
          "interpolated quartiles across reachable draws:")
    print_table(
        ("Correlation (input)", f"In {TUNED_SWING_MIN:g}-{TUNED_SWING_MAX:g} deg window",
         "Unreachable", "Min", "Q1", "Median", "Q3", "Max"),
        ext_corr_rows,
    )


def print_arm_radius_sweep(nominal, swing):
    nominal_radius = nominal["pad_radius"]
    target_y = front_y(nominal, swing)
    table_rows = []
    for offset in range(-2, 3):
        radius = nominal_radius + offset
        varied = dict(nominal, pad_radius=radius)
        rest_y = front_y(varied)
        table_rows.append(tuple(map(_fmt_num, (
            radius, rest_y - FLAT_FACE, rest_y - TILTED_FACE,
            swing_for_front_y(varied, TILTED_FACE), swing_for_front_y(varied, target_y),
            wall_force_projection(varied, swing),
        ))))

    print("Two-spoke arm radius sensitivity (descriptive analysis).")
    print(f"R is the CAD pad_radius from the shaft axis to the pad centre. "
          f"Samples span {nominal_radius - 2:g} to {nominal_radius + 2:g} mm in 1 mm steps "
          f"around nominal R = {nominal_radius:g} mm. Pad disc radius and felt thickness stay fixed.")
    print(f"First touch is at the out-tilted half. Required swing targets {TILTED_FACE - target_y:.2f} mm "
          f"of press depth (nominal radius at {swing:g} deg swing).")
    print(f"Wall force is the wall-directed tangential-force projection at the fixed {swing:g} deg "
          f"reference swing and nominal torque ({TORQUE_KG_CM:g} kg cm).")
    print("Negative swing means the pad is already past that position at rest. "
          "n/a means the face or target is unreachable in this geometry.\n")
    print_table(("R (mm)", "rest flat (mm)", "rest tilted (mm)",
                 "first touch (deg)", "required swing (deg)", "wall force (N)"), table_rows)


def print_asymmetric_pad_radius_sweep(nominal, swing, radius_diffs):
    nominal_radius = nominal["pad_radius"]
    if not isfinite(nominal_radius) or nominal_radius <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --asymmetric-pad-radius-sweep")
    target_y = front_y(nominal, swing)
    lower_rest_y = front_y(nominal)
    lower_cells = tuple(map(_fmt_num, (
        lower_rest_y - FLAT_FACE,
        lower_rest_y - TILTED_FACE,
        swing_for_front_y(nominal, TILTED_FACE),
        swing_for_front_y(nominal, target_y),
    )))
    table_rows = []
    for diff in radius_diffs:
        upper_radius = nominal_radius + diff
        if not isfinite(upper_radius) or upper_radius <= 0:
            raise ValueError(
                f"--radius-diffs value {diff:g} gives non-positive or non-finite pad_radius"
            )
        varied = dict(nominal, pad_radius=upper_radius)
        upper_rest_y = front_y(varied)
        upper_cells = tuple(map(_fmt_num, (
            upper_rest_y - FLAT_FACE,
            upper_rest_y - TILTED_FACE,
            swing_for_front_y(varied, TILTED_FACE),
            swing_for_front_y(varied, target_y),
        )))
        table_rows.append((_fmt_signed(diff), *upper_cells, *lower_cells))

    print("Asymmetric pad radius at nominal geometry (descriptive analysis).")
    print("Radius differences are analysis inputs, not measurements.")
    print(f"Nominal pad_radius is {nominal_radius:g} mm for both pads. Each stated difference "
          "is added to the upper pad's pad_radius while the lower pad stays at nominal "
          f"{nominal_radius:g} mm (applying the difference to the lower pad swaps the upper and lower results).")
    print("Shaft position, rest angle, pad disc radius and felt thickness stay at their nominal values.")
    print(f"First touch is at each pad's out-tilted half. Required swing targets "
          f"{TILTED_FACE - target_y:.2f} mm of press depth into the out-tilted half "
          f"(nominal depth at {swing:g} deg swing).")
    print("Negative swing means the pad is already past that position at rest. "
          "n/a means the face or target is unreachable in this geometry.\n")
    headers = ("radius diff (mm)",) + tuple(
        f"{pad} {metric}" for pad in ("upper", "lower")
        for metric in ("rest flat (mm)", "rest tilted (mm)", "first touch (deg)", "required swing (deg)")
    )
    print_table(headers, table_rows)


def print_horn_tolerance_sweep(nominal, swing, horn_tolerances):
    nominal_radius = nominal["pad_radius"]
    if not isfinite(nominal_radius) or nominal_radius <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --horn-tolerance-sweep")
    target_y = front_y(nominal, swing)
    nominal_depth = TILTED_FACE - target_y
    if nominal_depth <= 0:
        raise ValueError("--swing must give positive nominal press depth for --horn-tolerance-sweep")
    table_rows = []
    for tol in horn_tolerances:
        radius = nominal_radius + tol
        if not isfinite(radius) or radius <= 0:
            raise ValueError(
                f"--horn-tolerances value {tol:g} gives non-positive or non-finite effective radius"
            )
        varied = dict(nominal, pad_radius=radius)
        rest_y = front_y(varied)
        if not isfinite(rest_y):
            raise ValueError(f"rest position overflows at horn tolerance {tol:g}")
        touch_swing = swing_for_front_y(varied, TILTED_FACE)
        req_swing = swing_for_front_y(varied, target_y)
        wall_f = wall_force_projection(varied, req_swing) if req_swing is not None else None
        if wall_f is not None and not isfinite(wall_f):
            raise ValueError(f"wall force overflows at horn tolerance {tol:g}")
        table_rows.append((
            _fmt_signed(tol),
            *map(_fmt_num, (
                radius,
                rest_y - FLAT_FACE,
                rest_y - TILTED_FACE,
                touch_swing,
                req_swing,
                wall_f,
            )),
        ))

    print("Servo horn length tolerance at nominal geometry (descriptive analysis).")
    print("Horn hole position tolerances are stated analysis inputs, not measurements, "
          "distinct from the #285 arm-radius redesign sweep.")
    print(f"Nominal configuration: shaft_y {nominal['shaft_y']:g} mm, "
          f"spoke_angle {nominal['spoke_angle']:g} deg, pad_radius {nominal_radius:g} mm, "
          f"pad_r {nominal['pad_r']:g} mm, felt {nominal['felt']:g} mm.")
    print(f"Each stated tolerance shifts effective pad_radius R from nominal {nominal_radius:g} mm "
          "for both spokes while shaft position, rest angle, pad disc radius and felt thickness stay fixed.")
    print(f"First touch is at the out-tilted half. Required swing targets {nominal_depth:.2f} mm "
          f"of press depth into the out-tilted half (nominal R at {swing:g} deg swing).")
    print("Wall force is the wall-directed projection of the tangential pad force (T/R * sin phi) "
          f"at the required swing and nominal torque ({TORQUE_KG_CM:g} kg cm), not the contact normal force.")
    print(f"At nominal torque (scale 1), {discrepancy_note(nominal)}")
    print("The 2-4 N rocker force estimate remains unverified.")
    print("Negative swing means the pad is already past that position at rest. "
          "n/a means the face or target is unreachable in this geometry.\n")
    print_table(("horn tol (mm)", "effective R (mm)", "rest flat (mm)", "rest tilted (mm)",
                 "first touch (deg)", "required swing (deg)", "wall force (N)"), table_rows)


def print_arm_flex_sweep(nominal, swing, deflections):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --arm-flex-sweep")
    nominal_depth = TILTED_FACE - front_y(nominal, swing)
    if nominal_depth <= 0:
        raise ValueError("--swing must give positive nominal press depth for --arm-flex-sweep")

    touch = swing_for_front_y(nominal, TILTED_FACE)
    touch_margin = swing - touch if touch is not None else None
    table_rows = []
    for deflection in deflections:
        # The full-press target is the depth reached at the reference swing without flex.
        effective_swing = swing - deflection
        required_swing = swing + deflection
        table_rows.append((f"{deflection:g}", *map(_fmt_num, (
            effective_swing, touch, required_swing, touch_margin, effective_swing - swing,
        ))))

    print("Printed arm flex at nominal geometry (descriptive analysis).")
    print("Angular deflections at the reference press load are illustrative analysis inputs.")
    print(f"The full-press target is {nominal_depth:.2f} mm of depth into the out-tilted half, "
          f"reached at {swing:g} deg without flex.")
    print("First touch uses the unloaded geometry. At full press, effective swing equals "
          "commanded swing minus the stated deflection.")
    print(f"Margins subtract each threshold from the {swing:g} deg reference command. "
          "Negative margins are shortfalls. n/a means the threshold is unreachable.\n")
    print_table(("arm flex (deg)", "effective swing at reference (deg)", "first touch (deg)",
                 "required swing (deg)", "first-touch margin (deg)", "full-press margin (deg)"),
                table_rows)


def print_horn_flex_sweep(nominal, swing, twists):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --horn-flex-sweep")
    nominal_depth = TILTED_FACE - front_y(nominal, swing)
    if nominal_depth <= 0:
        raise ValueError("--swing must give positive nominal press depth for --horn-flex-sweep")

    touch = swing_for_front_y(nominal, TILTED_FACE)
    touch_margin = swing - touch if touch is not None else None
    touch_margin_change = 0.0 if touch is not None else None
    table_rows = []
    for twist in twists:
        twist = 0.0 if twist == 0 else twist
        # The full-press target is the depth reached at the reference swing without horn twist.
        effective_swing = swing - twist
        required_swing = swing + twist
        table_rows.append((f"{twist:g}", *map(_fmt_num, (
            effective_swing, twist, touch, required_swing,
            touch_margin, touch_margin_change, -twist,
        ))))

    print("Servo horn torsional flex at nominal geometry (descriptive analysis).")
    print("Horn twist angles at the reference press load are illustrative analysis inputs, "
          "not measurements.")
    print(f"The full-press target is {nominal_depth:.2f} mm of depth into the out-tilted half, "
          f"reached at {swing:g} deg without horn twist.")
    print("First touch uses the unloaded geometry. At full press, effective swing equals "
          "commanded swing minus the stated horn twist, giving an effective swing loss equal to the twist.")
    print(f"Margins subtract each threshold from the {swing:g} deg reference command. "
          "Margin changes are relative to zero twist, where the full-press margin is zero. "
          "Negative margins are shortfalls. n/a means the threshold is unreachable.\n")
    print_table(("horn twist (deg)", "effective swing (deg)", "effective swing loss (deg)",
                 "first touch (deg)", "required swing (deg)", "first-touch margin (deg)",
                 "first-touch margin change (deg)", "full-press margin change (deg)"),
                table_rows)


def print_command_lag_sweep(nominal, swing, lag_fractions):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --command-lag-sweep")
    nominal_depth = TILTED_FACE - front_y(nominal, swing)
    if nominal_depth <= 0:
        raise ValueError("--swing must give positive nominal press depth for --command-lag-sweep")

    touch = swing_for_front_y(nominal, TILTED_FACE)
    table_rows = []
    for lag in lag_fractions:
        effective = swing * (1 - lag)
        depth = TILTED_FACE - front_y(nominal, effective)
        touch_margin = effective - touch if touch is not None else None
        table_rows.append((f"{lag * 100:g}", *map(_fmt_num, (
            effective, depth, touch, touch_margin, effective - swing,
        ))))

    print("Servo command lag at nominal geometry (descriptive analysis).")
    print("Lag fractions are illustrative analysis inputs for the share of commanded swing "
          "still outstanding when the hold begins.")
    print(f"Effective swing equals the {swing:g} deg command multiplied by (1 - lag fraction). "
          f"The full-press target is the zero-lag depth of {nominal_depth:.2f} mm.")
    print("First touch is the geometric swing to the out-tilted half. Margins subtract the "
          "first-touch and full-press swings from the effective swing.")
    print("Negative depth is a gap at hold start. Negative margins are shortfalls. "
          "n/a means the threshold is unreachable.\n")
    print_table(("lag (%)", "effective swing (deg)", "press depth (mm)", "first touch (deg)",
                 "first-touch margin (deg)", "full-press margin (deg)"), table_rows)


def print_rocker_stiffness_sweep(nominal, swing, scales):
    nominal_depth = TILTED_FACE - front_y(nominal, swing)
    if nominal_depth <= 0:
        raise ValueError("--swing must give positive nominal press depth for --rocker-stiffness-sweep")

    touch_swing = swing_for_front_y(nominal, TILTED_FACE)
    table_rows = []
    for scale in scales:
        depth = scale * nominal_depth
        if not isfinite(depth):
            raise ValueError(f"target press depth overflows at rocker stiffness scale {scale:g}")
        required_swing = swing_for_front_y(nominal, TILTED_FACE - depth)
        wall_force = (wall_force_projection(nominal, required_swing)
                      if required_swing is not None else None)
        table_rows.append((f"{scale:g}", *map(_fmt_num, (depth, touch_swing, required_swing, wall_force))))

    print("Rocker stiffness at nominal geometry (descriptive analysis).")
    print(f"Each illustrative stiffness scale multiplies the nominal {nominal_depth:.2f} mm "
          f"press depth at the {swing:g} deg reference swing.")
    print("Press depth starts at first touch with the out-tilted half, which is fixed across the sweep.")
    print("Wall force is the wall-directed projection of the tangential pad force at the required swing "
          f"and nominal torque ({TORQUE_KG_CM:g} kg cm).")
    print("The 2-4 N rocker force estimate remains unverified.")
    print("n/a means the target is unreachable in this geometry.\n")
    print_table(("stiffness scale (x)", "target depth (mm)", "first touch (deg)",
                 "required swing (deg)", "wall force (N)"), table_rows)


def print_travel_scale_sweep(nominal, swing, scales):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --travel-scale-sweep")
    nominal_travel = TILTED_FACE - front_y(nominal, swing)
    if nominal_travel <= 0:
        raise ValueError("--swing must give positive nominal press depth for --travel-scale-sweep")

    touch_swing = swing_for_front_y(nominal, TILTED_FACE)
    table_rows = []
    for scale in scales:
        travel = scale * nominal_travel
        if not isfinite(travel):
            raise ValueError(f"target press travel overflows at travel scale {scale:g}")
        required_swing = swing_for_front_y(nominal, TILTED_FACE - travel)
        wall_force = (wall_force_projection(nominal, required_swing)
                      if required_swing is not None else None)
        if wall_force is not None and not isfinite(wall_force):
            raise ValueError(f"wall force overflows at travel scale {scale:g}")
        table_rows.append((f"{scale:g}", *map(_fmt_num, (travel, touch_swing, required_swing, wall_force))))

    print("Required press travel scale at nominal geometry (descriptive analysis).")
    print("Travel scale multipliers are illustrative analysis inputs, not measurements.")
    print(f"Nominal configuration: shaft_y {nominal['shaft_y']:g} mm, "
          f"spoke_angle {nominal['spoke_angle']:g} deg, pad_radius {nominal['pad_radius']:g} mm, "
          f"pad_r {nominal['pad_r']:g} mm, felt {nominal['felt']:g} mm.")
    print(f"Each travel scale multiplies the nominal {nominal_travel:.2f} mm required press travel "
          f"into the out-tilted half at the {swing:g} deg reference swing.")
    print("Press travel starts at first touch with the out-tilted half, which stays fixed across the sweep.")
    print("Wall force is the wall-directed projection of the tangential pad force (T/R * sin phi) "
          f"at the required swing and nominal torque ({TORQUE_KG_CM:g} kg cm), not the contact normal force.")
    print(f"At nominal torque (scale 1), {discrepancy_note(nominal)}")
    print("The 2-4 N rocker force estimate remains unverified.")
    print("n/a means the target is unreachable in this geometry.\n")
    print_table(("travel scale (x)", "target travel (mm)", "first touch (deg)",
                 "required swing (deg)", "wall force (N)"), table_rows)


def print_torque_scale_sweep(nominal, swing, scales):
    if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
        raise ValueError("nominal pad_radius must be finite and positive for --torque-scale-sweep")
    phi_deg = nominal["spoke_angle"] - swing
    nominal_torque_n_mm = TORQUE_KG_CM * G * 10
    table_rows = []
    for scale in scales:
        torque_kg_cm = TORQUE_KG_CM * scale
        f_t = tangential_force(nominal, scale)
        wall_f = wall_force_projection(nominal, swing, scale)
        if not (isfinite(torque_kg_cm) and isfinite(f_t) and isfinite(wall_f)):
            raise ValueError(f"force overflows at torque scale {scale:g}")
        table_rows.append((f"{scale:g}", *map(_fmt_num, (torque_kg_cm, f_t, wall_f))))

    print("Servo torque scale at nominal geometry (descriptive analysis).")
    print(f"Nominal configuration: spoke_angle {nominal['spoke_angle']:g} deg, "
          f"pad_radius {nominal['pad_radius']:g} mm, swing {swing:g} deg (spoke angle phi = {phi_deg:g} deg).")
    print(f"Each illustrative torque scale multiplies nominal servo torque "
          f"({TORQUE_KG_CM:g} kg cm = {nominal_torque_n_mm:.0f} N mm); geometry and swing stay fixed.")
    print("Tangential force is T/R along the arc at the pad centre. "
          "Wall force is its wall-directed projection (T/R * sin phi), not the contact normal force.")
    print(f"At nominal torque (scale 1), {discrepancy_note(nominal)}")
    print("The 2-4 N rocker force estimate remains unverified.\n")
    print_table(("torque scale (x)", "torque (kg cm)", "tangential force (N)", "wall force (N)"),
                table_rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--delta", default=None, help="length change for single-input mode, mm (default 1)")
    parser.add_argument("--delta-deg", default=None, help="spoke angle change for single-input mode, deg (default 1)")
    parser.add_argument("--swing", help="press swing for depth/target depth, deg (default 11)")
    parser.add_argument("--sweep", action="store_true",
                        help="print a descriptive unit-variation parameter sweep table")
    parser.add_argument("--seating-error-sweep", action="store_true",
                        help="sweep nominal arm seating error from -3 to +3 deg in 1 deg steps")
    parser.add_argument("--rest-trim-sweep", action="store_true",
                        help="sweep stated deliberate servo rest-angle trim offsets around the 90 deg rest angle at nominal geometry")
    parser.add_argument("--rest-trims", default=None,
                        help="comma-separated servo rest-angle trim offset analysis inputs around 90 deg, "
                             f"deg (default {DEFAULT_REST_TRIMS})")
    parser.add_argument("--trim-offset-sweep", action="store_true",
                        help="sweep combined shaft offsets (#207) and deliberate servo rest-angle trims "
                             "(#448) and report trim needed to return required swing to nominal")
    parser.add_argument("--seating-fraction-sweep", action="store_true",
                        help="sweep bracket seating-cancellation fractions across the default 81-row grid")
    parser.add_argument("--seating-fractions", default=None,
                        help="comma-separated seating-cancellation fraction analysis inputs from 0 to 1 "
                             f"(default {DEFAULT_SEATING_FRACTIONS})")
    parser.add_argument("--pad-tilt-sweep", action="store_true",
                        help="compare adhesive pad tilt across the default sweep grid with and without seating cancellation")
    parser.add_argument("--tape-tolerance-sweep", action="store_true",
                        help="compare required swing and 27-row grid in-window fraction across stated adhesive tape thicknesses around the nominal 1 mm foam case")
    parser.add_argument("--tape-thicknesses", default=None,
                        help="comma-separated adhesive tape thickness analysis inputs, mm >= 0 "
                             f"(default {DEFAULT_TAPE_THICKNESSES} for --tape-tolerance-sweep and "
                             f"--monte-carlo, {DEFAULT_THICKNESS_STACK_TAPES} for --thickness-stack-sweep)")
    parser.add_argument("--inverse-tuning", action="store_true",
                        help="list integer swing settings with both bench tuning margins non-negative")
    parser.add_argument("--felt-compression-sweep", action="store_true",
                        help="compare nominal and compressed arm pad felt at nominal geometry")
    parser.add_argument("--thickness-stack-sweep", action="store_true",
                        help="compare combined foam tape thickness (#228/#424) and arm pad felt compression (#261) at nominal geometry")
    parser.add_argument("--felt-thicknesses", default=None,
                        help="comma-separated remaining arm pad felt thickness analysis inputs, mm >= 0 "
                             f"(default {DEFAULT_FELT_THICKNESSES})")
    parser.add_argument("--spline-offset-sweep", action="store_true",
                        help="compare one-tooth horn seating offsets across the shaft-offset axis")
    parser.add_argument("--spline-teeth-sweep", action="store_true",
                        help="sweep stated horn spline tooth counts for a one-tooth seating error at nominal geometry")
    parser.add_argument("--spline-teeth", default=None,
                        help="comma-separated positive integer horn spline tooth count analysis inputs "
                             f"(default {DEFAULT_SPLINE_TEETH})")
    parser.add_argument("--shaft-offsets", default=None,
                        help=f"comma-separated shaft-offset deltas from CAD shaft_offset_y, mm (default {DEFAULT_SHAFT_OFFSETS})")
    parser.add_argument("--foam-tapes", default=None,
                        help=f"comma-separated foam-tape thicknesses under bracket, mm >= 0 (default {DEFAULT_FOAM_TAPES})")
    parser.add_argument("--print-tols", default=None,
                        help=f"comma-separated print Y-stackup tolerances, mm (default {DEFAULT_PRINT_TOLS})")
    parser.add_argument("--torque-scales", default=None,
                        help="comma-separated servo supply/torque multipliers > 0 "
                             f"(default {DEFAULT_TORQUE_SCALES} for --sweep, "
                             f"{DEFAULT_TORQUE_SCALE_SWEEP} for --torque-scale-sweep)")
    parser.add_argument("--rest-angle-offsets", default=None,
                        help="comma-separated offsets from CAD spoke_angle in deg, "
                             "with resulting angles in 0-180 deg "
                             f"(default {DEFAULT_REST_ANGLE_OFFSETS})")
    parser.add_argument("--plate-protrusion-sweep", action="store_true",
                        help="compare wall plate protrusion offsets at nominal geometry")
    parser.add_argument("--plate-offsets", default=None,
                        help=f"comma-separated deltas from the U0 plate face, mm (default {DEFAULT_PLATE_OFFSETS})")
    parser.add_argument("--bracket-creep-sweep", action="store_true",
                        help="compare swing growth and margin changes for hypothetical outward bracket drift")
    parser.add_argument("--creep-months",
                        help=f"comma-separated elapsed month analysis inputs >= 0 (default {DEFAULT_CREEP_MONTHS})")
    parser.add_argument("--creep-drifts",
                        help=f"comma-separated outward drift analysis inputs, mm >= 0 (default {DEFAULT_CREEP_DRIFTS})")
    parser.add_argument("--plate-dome-sweep", action="store_true",
                        help="compare assumed dome heights at the rocker centre at nominal arm geometry")
    parser.add_argument("--dome-heights",
                        help="comma-separated rocker centre rise analysis inputs, "
                             f"mm >= 0 (default {DEFAULT_DOME_HEIGHTS})")
    parser.add_argument("--rocker-pivot-offset-sweep", action="store_true",
                        help="compare pivot offsets along the rocker face at nominal arm geometry")
    parser.add_argument("--pivot-offsets",
                        help="comma-separated pivot offset analysis inputs from the nominal center, "
                             f"mm (default {DEFAULT_PIVOT_OFFSETS})")
    parser.add_argument("--vertical-offset-sweep", action="store_true",
                        help="compare servo centre vertical offsets above and below rocker-centre height at nominal arm geometry")
    parser.add_argument("--vertical-offsets",
                        help="comma-separated servo centre vertical offset analysis inputs from rocker-centre height, "
                             f"mm (default {DEFAULT_VERTICAL_OFFSETS})")
    parser.add_argument("--dome-vertical-sweep", action="store_true",
                        help="compare combined plate dome heights and servo centre vertical offsets at nominal arm geometry")
    parser.add_argument("--arm-radius-sweep", action="store_true",
                        help="compare arm radii from nominal minus 2 mm to nominal plus 2 mm")
    parser.add_argument("--asymmetric-pad-radius-sweep", action="store_true",
                        help="compare per-pad clearances, first touch and required swing for stated pad-radius differences")
    parser.add_argument("--radius-diffs",
                        help="comma-separated pad_radius difference analysis inputs applied to the upper pad, "
                             f"mm (default {DEFAULT_RADIUS_DIFFS})")
    parser.add_argument("--horn-tolerance-sweep", action="store_true",
                        help="compare required swing and wall-directed force projection across stated horn hole position tolerances around nominal R")
    parser.add_argument("--horn-tolerances",
                        help="comma-separated horn hole position tolerance analysis inputs around nominal pad_radius, "
                             f"mm (default {DEFAULT_HORN_TOLERANCES})")
    parser.add_argument("--arm-flex-sweep", action="store_true",
                        help="compare nominal swing margins for assumed printed-arm deflections")
    parser.add_argument("--flex-deflections",
                        help="comma-separated angular deflection analysis inputs at the reference press load, "
                             f"deg >= 0 (default {DEFAULT_FLEX_DEFLECTIONS})")
    parser.add_argument("--horn-flex-sweep", action="store_true",
                        help="compare nominal effective swing loss and margin changes for assumed servo-horn twist")
    parser.add_argument("--horn-twists",
                        help="comma-separated horn twist angle analysis inputs at the reference press load, "
                             f"deg >= 0 (default {DEFAULT_HORN_TWISTS})")
    parser.add_argument("--command-lag-sweep", action="store_true",
                        help="compare nominal travel and margins at hold start for assumed servo lag")
    parser.add_argument("--lag-fractions",
                        help="comma-separated analysis inputs from 0 to 1 for the share of swing "
                             f"outstanding at hold start (default {DEFAULT_LAG_FRACTIONS})")
    parser.add_argument("--rocker-stiffness-sweep", action="store_true",
                        help="scale required rocker press depth at nominal geometry and torque")
    parser.add_argument("--rocker-stiffness-scales",
                        help="comma-separated press-depth multipliers > 0 "
                             f"(default {DEFAULT_ROCKER_STIFFNESS_SCALES})")
    parser.add_argument("--travel-scale-sweep", action="store_true",
                        help="scale required press travel at nominal geometry and report required swing and wall-directed force")
    parser.add_argument("--travel-scales",
                        help="comma-separated required press travel multiplier analysis inputs > 0 "
                             f"(default {DEFAULT_TRAVEL_SCALES})")
    parser.add_argument("--torque-scale-sweep", action="store_true",
                        help="scale nominal servo torque at nominal geometry and report tangential and wall-directed forces")
    parser.add_argument("--worst-corner", action="store_true",
                        help="compare nominal, adverse and favourable reach across studied endpoints")
    parser.add_argument("--axis-ranking", action="store_true",
                        help="append individual adverse-endpoint contributions to --worst-corner")
    parser.add_argument("--monte-carlo", action="store_true",
                        help="sample required swing with all six studied reach inputs varied together")
    parser.add_argument("--correlated-draws", action="store_true",
                        help="append correlated shaft-offset and pad-tilt draws to --monte-carlo")
    parser.add_argument("--shaft-tilt-correlations", default=None,
                        help="comma-separated shaft-offset/pad-tilt correlation analysis inputs from -1 to 1 "
                             f"for --monte-carlo (default {DEFAULT_SHAFT_TILT_CORRELATIONS})")
    parser.add_argument("--tolerance-axes", action="store_true",
                        help="append extended --monte-carlo results adding #416 horn length and "
                             "#424 tape thickness tolerance axes")
    parser.add_argument("--rest-trim-mitigation", action="store_true",
                        help="append a rest-angle trim mitigation view to --monte-carlo, drawing the "
                             "trim uniformly within the --rest-trims range")
    parser.add_argument("--mc-axis-ranking", action="store_true",
                        help="append a per-axis contribution ranking of the required-swing spread "
                             "to --monte-carlo, holding one axis nominal at a time")
    parser.add_argument("--mc-cancel-fraction", action="store_true",
                        help="append a view to --monte-carlo drawing the seating-cancellation "
                             "fraction per unit, uniformly within --cancel-fraction-range")
    parser.add_argument("--mc-delta-fractions", action="store_true",
                        help="append the fraction of --monte-carlo draws covered by each integer "
                             "tuning delta, unmitigated and with full seating cancellation")
    parser.add_argument("--cancel-fraction-range", default=None,
                        help="LOW,HIGH percent range (0 to 100) for --mc-cancel-fraction "
                             "(default 0,100)")
    raw_argv = sys.argv[1:] if argv is None else list(argv)
    args = parser.parse_args(normalize_argv(raw_argv))
    if args.axis_ranking and not args.worst_corner:
        parser.exit(2, "INVALID: --axis-ranking requires --worst-corner\n")
    if args.correlated_draws and not args.monte_carlo:
        parser.exit(2, "INVALID: --correlated-draws requires --monte-carlo\n")
    if args.shaft_tilt_correlations is not None and not args.monte_carlo:
        parser.exit(2, "INVALID: --shaft-tilt-correlations requires --monte-carlo\n")
    if args.rest_trim_mitigation and not args.monte_carlo:
        parser.exit(2, "INVALID: --rest-trim-mitigation requires --monte-carlo\n")
    if args.mc_axis_ranking and not args.monte_carlo:
        parser.exit(2, "INVALID: --mc-axis-ranking requires --monte-carlo\n")
    if args.mc_cancel_fraction and not args.monte_carlo:
        parser.exit(2, "INVALID: --mc-cancel-fraction requires --monte-carlo\n")
    if args.mc_delta_fractions and not args.monte_carlo:
        parser.exit(2, "INVALID: --mc-delta-fractions requires --monte-carlo\n")
    if args.cancel_fraction_range is not None and not args.mc_cancel_fraction:
        parser.exit(2, "INVALID: --cancel-fraction-range requires --mc-cancel-fraction\n")
    if args.tolerance_axes and not args.monte_carlo:
        parser.exit(2, "INVALID: --tolerance-axes requires --monte-carlo\n")
    if args.monte_carlo and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("monte_carlo", "correlated_draws", "shaft_tilt_correlations",
                        "tolerance_axes", "horn_tolerances", "tape_thicknesses",
                        "rest_trim_mitigation", "rest_trims", "mc_axis_ranking",
                        "mc_cancel_fraction", "cancel_fraction_range", "mc_delta_fractions")
    ):
        parser.exit(2, "INVALID: --monte-carlo is a standalone study using the existing ranges\n")
    creep_inputs = ("creep_months", "creep_drifts")
    if args.bracket_creep_sweep and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("bracket_creep_sweep", "swing", *creep_inputs)
    ):
        parser.exit(2, "INVALID: --bracket-creep-sweep is a standalone study mode\n")
    if not args.bracket_creep_sweep and any(getattr(args, name) is not None for name in creep_inputs):
        parser.exit(2, "INVALID: --creep-months and --creep-drifts require --bracket-creep-sweep\n")
    if args.horn_flex_sweep and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("horn_flex_sweep", "swing", "horn_twists")
    ):
        parser.exit(2, "INVALID: --horn-flex-sweep is a standalone study mode\n")
    if args.horn_twists is not None and not args.horn_flex_sweep:
        parser.exit(2, "INVALID: --horn-twists requires --horn-flex-sweep\n")
    if args.asymmetric_pad_radius_sweep and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("asymmetric_pad_radius_sweep", "swing", "radius_diffs")
    ):
        parser.exit(2, "INVALID: --asymmetric-pad-radius-sweep is a standalone study mode\n")
    if args.radius_diffs is not None and not args.asymmetric_pad_radius_sweep:
        parser.exit(2, "INVALID: --radius-diffs requires --asymmetric-pad-radius-sweep\n")
    if args.horn_tolerance_sweep and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("horn_tolerance_sweep", "swing", "horn_tolerances")
    ):
        parser.exit(2, "INVALID: --horn-tolerance-sweep is a standalone study mode\n")
    if args.horn_tolerances is not None and not (args.horn_tolerance_sweep or args.monte_carlo):
        parser.exit(2, "INVALID: --horn-tolerances requires --horn-tolerance-sweep or --monte-carlo\n")
    if args.vertical_offset_sweep and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("vertical_offset_sweep", "swing", "vertical_offsets")
    ):
        parser.exit(2, "INVALID: --vertical-offset-sweep is a standalone study mode\n")
    if args.dome_vertical_sweep and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("dome_vertical_sweep", "swing", "dome_heights", "vertical_offsets")
    ):
        parser.exit(2, "INVALID: --dome-vertical-sweep is a standalone study mode\n")
    if args.vertical_offsets is not None and not (args.vertical_offset_sweep or args.dome_vertical_sweep):
        parser.exit(2, "INVALID: --vertical-offsets requires --vertical-offset-sweep or --dome-vertical-sweep\n")
    if args.travel_scale_sweep and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("travel_scale_sweep", "swing", "travel_scales")
    ):
        parser.exit(2, "INVALID: --travel-scale-sweep is a standalone study mode\n")
    if args.travel_scales is not None and not args.travel_scale_sweep:
        parser.exit(2, "INVALID: --travel-scales requires --travel-scale-sweep\n")
    if args.seating_fraction_sweep and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("seating_fraction_sweep", "swing", "seating_fractions")
    ):
        parser.exit(2, "INVALID: --seating-fraction-sweep is a standalone study mode\n")
    if args.seating_fractions is not None and not args.seating_fraction_sweep:
        parser.exit(2, "INVALID: --seating-fractions requires --seating-fraction-sweep\n")
    if args.rest_trim_sweep and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("rest_trim_sweep", "swing", "rest_trims")
    ):
        parser.exit(2, "INVALID: --rest-trim-sweep is a standalone study mode\n")
    if args.trim_offset_sweep and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("trim_offset_sweep", "swing", "shaft_offsets", "rest_trims")
    ):
        parser.exit(2, "INVALID: --trim-offset-sweep is a standalone study mode\n")
    if args.rest_trims is not None and not (
            args.rest_trim_sweep or args.trim_offset_sweep or args.rest_trim_mitigation):
        parser.exit(2, "INVALID: --rest-trims requires --rest-trim-sweep, --trim-offset-sweep "
                       "or --rest-trim-mitigation\n")
    if args.spline_teeth_sweep and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("spline_teeth_sweep", "swing", "spline_teeth")
    ):
        parser.exit(2, "INVALID: --spline-teeth-sweep is a standalone study mode\n")
    if args.spline_teeth is not None and not args.spline_teeth_sweep:
        parser.exit(2, "INVALID: --spline-teeth requires --spline-teeth-sweep\n")
    if args.tape_tolerance_sweep and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("tape_tolerance_sweep", "swing", "tape_thicknesses")
    ):
        parser.exit(2, "INVALID: --tape-tolerance-sweep is a standalone study mode\n")
    if args.thickness_stack_sweep and any(
        value is not None and value is not False for name, value in vars(args).items()
        if name not in ("thickness_stack_sweep", "swing", "tape_thicknesses", "felt_thicknesses")
    ):
        parser.exit(2, "INVALID: --thickness-stack-sweep is a standalone study mode\n")
    if args.felt_thicknesses is not None and not args.thickness_stack_sweep:
        parser.exit(2, "INVALID: --felt-thicknesses requires --thickness-stack-sweep\n")
    if args.tape_thicknesses is not None and not (
        args.tape_tolerance_sweep or args.monte_carlo or args.thickness_stack_sweep
    ):
        parser.exit(
            2,
            "INVALID: --tape-thicknesses requires --tape-tolerance-sweep, "
            "--thickness-stack-sweep or --monte-carlo\n",
        )

    sweep_only_opts_given = any(getattr(args, name) is not None
                                for name in ("foam_tapes", "print_tols", "rest_angle_offsets"))
    sweep_opts_given = sweep_only_opts_given or args.torque_scales is not None
    if args.dome_heights is not None and not (args.plate_dome_sweep or args.dome_vertical_sweep):
        parser.exit(2, "INVALID: --dome-heights requires --plate-dome-sweep or --dome-vertical-sweep\n")
    if args.plate_dome_sweep and (
        args.sweep or args.seating_error_sweep or args.pad_tilt_sweep or args.inverse_tuning
        or args.felt_compression_sweep or args.spline_offset_sweep or args.plate_protrusion_sweep
        or args.rocker_pivot_offset_sweep or args.arm_radius_sweep or args.arm_flex_sweep
        or args.command_lag_sweep or args.rocker_stiffness_sweep or args.torque_scale_sweep
        or args.worst_corner or sweep_opts_given or args.shaft_offsets is not None
        or args.plate_offsets is not None or args.pivot_offsets is not None
        or args.rocker_stiffness_scales is not None or args.flex_deflections is not None
        or args.lag_fractions is not None or args.delta is not None or args.delta_deg is not None
        or args.swing is not None
    ):
        parser.exit(2, "INVALID: --plate-dome-sweep is a standalone study mode\n")
    if args.pivot_offsets is not None and not args.rocker_pivot_offset_sweep:
        parser.exit(2, "INVALID: --pivot-offsets requires --rocker-pivot-offset-sweep\n")
    if args.rocker_pivot_offset_sweep and (
        args.sweep or args.seating_error_sweep or args.pad_tilt_sweep or args.inverse_tuning
        or args.felt_compression_sweep or args.spline_offset_sweep or args.plate_protrusion_sweep
        or args.arm_radius_sweep or args.arm_flex_sweep or args.command_lag_sweep
        or args.rocker_stiffness_sweep or args.torque_scale_sweep or args.worst_corner
        or sweep_opts_given or args.shaft_offsets is not None or args.plate_offsets is not None
        or args.rocker_stiffness_scales is not None or args.flex_deflections is not None
        or args.lag_fractions is not None or args.delta is not None or args.delta_deg is not None
    ):
        parser.exit(2, "INVALID: --rocker-pivot-offset-sweep is a standalone study mode\n")
    if args.lag_fractions is not None and not args.command_lag_sweep:
        parser.exit(2, "INVALID: --lag-fractions requires --command-lag-sweep\n")
    if args.command_lag_sweep and (
        args.sweep or args.seating_error_sweep or args.pad_tilt_sweep or args.inverse_tuning
        or args.felt_compression_sweep or args.spline_offset_sweep or args.plate_protrusion_sweep
        or args.arm_radius_sweep or args.arm_flex_sweep or args.rocker_stiffness_sweep
        or args.torque_scale_sweep or args.worst_corner or sweep_opts_given or args.shaft_offsets is not None
        or args.plate_offsets is not None or args.rocker_stiffness_scales is not None
        or args.flex_deflections is not None or args.delta is not None or args.delta_deg is not None
    ):
        parser.exit(2, "INVALID: --command-lag-sweep is a standalone study mode\n")
    if args.flex_deflections is not None and not args.arm_flex_sweep:
        parser.exit(2, "INVALID: --flex-deflections requires --arm-flex-sweep\n")
    if args.arm_flex_sweep and (
        args.sweep or args.seating_error_sweep or args.pad_tilt_sweep or args.inverse_tuning
        or args.felt_compression_sweep or args.spline_offset_sweep or args.plate_protrusion_sweep
        or args.arm_radius_sweep or args.rocker_stiffness_sweep or args.torque_scale_sweep
        or args.worst_corner or sweep_opts_given or args.shaft_offsets is not None
        or args.plate_offsets is not None or args.rocker_stiffness_scales is not None
        or args.delta is not None or args.delta_deg is not None
    ):
        parser.exit(2, "INVALID: --arm-flex-sweep is a standalone study mode\n")
    if args.worst_corner and (
        args.sweep or args.seating_error_sweep or args.pad_tilt_sweep or args.inverse_tuning
        or args.felt_compression_sweep or args.spline_offset_sweep or args.plate_protrusion_sweep
        or args.arm_radius_sweep or args.rocker_stiffness_sweep or args.torque_scale_sweep
        or sweep_opts_given or args.shaft_offsets is not None or args.plate_offsets is not None
        or args.rocker_stiffness_scales is not None or args.delta is not None or args.delta_deg is not None
    ):
        parser.exit(2, "INVALID: --worst-corner is a standalone study using the existing endpoints\n")
    if args.torque_scale_sweep and (
        args.sweep or args.seating_error_sweep or args.pad_tilt_sweep or args.inverse_tuning
        or args.felt_compression_sweep or args.spline_offset_sweep or args.plate_protrusion_sweep
        or args.arm_radius_sweep or args.rocker_stiffness_sweep or sweep_only_opts_given
        or args.shaft_offsets is not None or args.plate_offsets is not None
        or args.rocker_stiffness_scales is not None
        or args.delta is not None or args.delta_deg is not None
    ):
        parser.exit(2, "INVALID: --torque-scale-sweep is a standalone study mode\n")
    if args.rocker_stiffness_scales is not None and not args.rocker_stiffness_sweep:
        parser.exit(2, "INVALID: --rocker-stiffness-scales requires --rocker-stiffness-sweep\n")
    if args.rocker_stiffness_sweep and (
        args.sweep or args.seating_error_sweep or args.pad_tilt_sweep or args.inverse_tuning
        or args.felt_compression_sweep or args.spline_offset_sweep or args.plate_protrusion_sweep
        or args.arm_radius_sweep or sweep_opts_given or args.shaft_offsets is not None
        or args.delta is not None or args.delta_deg is not None
    ):
        parser.exit(2, "INVALID: --rocker-stiffness-sweep is a standalone study mode\n")
    if args.plate_offsets is not None and not args.plate_protrusion_sweep:
        parser.exit(2, "INVALID: --plate-offsets requires --plate-protrusion-sweep\n")
    if args.arm_radius_sweep and (
        args.sweep or args.seating_error_sweep or args.pad_tilt_sweep or args.inverse_tuning
        or args.felt_compression_sweep or args.spline_offset_sweep or args.plate_protrusion_sweep
        or sweep_opts_given or args.shaft_offsets is not None or args.delta is not None or args.delta_deg is not None
    ):
        parser.exit(2, "INVALID: --arm-radius-sweep is a standalone study mode\n")
    if args.plate_protrusion_sweep and (
        args.sweep or args.seating_error_sweep or args.pad_tilt_sweep or args.inverse_tuning
        or args.felt_compression_sweep or args.spline_offset_sweep or sweep_opts_given
        or args.shaft_offsets is not None or args.delta is not None or args.delta_deg is not None
    ):
        parser.exit(2, "INVALID: --plate-protrusion-sweep is a standalone study mode\n")
    if not args.sweep and (
        sweep_only_opts_given
        or (args.torque_scales is not None and not args.torque_scale_sweep)
        or (args.shaft_offsets is not None and not (args.spline_offset_sweep or args.trim_offset_sweep))
    ):
        parser.exit(2, "INVALID: --shaft-offsets/--foam-tapes/--print-tols/--torque-scales/"
                       "--rest-angle-offsets require --sweep\n")
    if args.sweep and (args.delta is not None or args.delta_deg is not None):
        parser.exit(2, "INVALID: --delta/--delta-deg apply to single-input mode, not --sweep\n")
    if args.seating_error_sweep and (args.sweep or args.delta is not None or args.delta_deg is not None):
        parser.exit(2, "INVALID: --seating-error-sweep cannot be combined with --sweep or --delta/--delta-deg\n")
    if args.pad_tilt_sweep and (args.sweep or args.seating_error_sweep
                               or args.delta is not None or args.delta_deg is not None):
        parser.exit(2, "INVALID: --pad-tilt-sweep cannot be combined with --sweep, --seating-error-sweep, "
                       "or --delta/--delta-deg\n")
    if args.inverse_tuning and (args.sweep or args.seating_error_sweep or args.pad_tilt_sweep
                                or args.delta is not None or args.delta_deg is not None):
        parser.exit(2, "INVALID: --inverse-tuning is a standalone study mode\n")
    if args.felt_compression_sweep and (args.sweep or args.seating_error_sweep or args.pad_tilt_sweep
                                       or args.inverse_tuning or args.delta is not None or args.delta_deg is not None):
        parser.exit(2, "INVALID: --felt-compression-sweep is a standalone study mode\n")
    if args.spline_offset_sweep and (args.sweep or args.seating_error_sweep or args.pad_tilt_sweep
                                    or args.inverse_tuning or args.felt_compression_sweep
                                    or args.delta is not None or args.delta_deg is not None):
        parser.exit(2, "INVALID: --spline-offset-sweep is a standalone study mode\n")

    swing = positive("11" if args.swing is None else args.swing, "--swing", parser)
    if args.inverse_tuning and swing != TUNED_SWING_MIN:
        parser.exit(2, f"INVALID: --inverse-tuning uses the fixed {TUNED_SWING_MIN:g} deg nominal swing\n")
    sweep_mode = args.sweep or args.pad_tilt_sweep or args.inverse_tuning or args.spline_offset_sweep
    try:
        nominal = read_inputs(
            sweep=sweep_mode or args.seating_fraction_sweep or args.tape_tolerance_sweep or args.trim_offset_sweep,
            pad_tilt=args.pad_tilt_sweep or args.worst_corner or args.monte_carlo,
        )
    except (OSError, ValueError) as error:
        parser.exit(2, f"INVALID: {error}\n")

    if (sweep_mode or args.seating_error_sweep or args.rest_trim_sweep or args.trim_offset_sweep
            or args.spline_teeth_sweep or args.seating_fraction_sweep
            or args.tape_tolerance_sweep or args.felt_compression_sweep
            or args.plate_protrusion_sweep or args.bracket_creep_sweep or args.arm_radius_sweep
            or args.asymmetric_pad_radius_sweep or args.horn_tolerance_sweep
            or args.rocker_stiffness_sweep
            or args.travel_scale_sweep or args.torque_scale_sweep
            or args.worst_corner or args.monte_carlo or args.arm_flex_sweep
            or args.horn_flex_sweep or args.command_lag_sweep
            or args.rocker_pivot_offset_sweep or args.vertical_offset_sweep
            or args.dome_vertical_sweep or args.thickness_stack_sweep) and swing > nominal["spoke_angle"]:
        parser.exit(2, f"INVALID: --swing {args.swing!r} exceeds nominal spoke_angle {nominal['spoke_angle']:g} deg\n")
    if args.bracket_creep_sweep:
        months = parse_number_list(
            DEFAULT_CREEP_MONTHS if args.creep_months is None else args.creep_months,
            "--creep-months", parser, allow_negative=False,
        )
        drifts = parse_number_list(
            DEFAULT_CREEP_DRIFTS if args.creep_drifts is None else args.creep_drifts,
            "--creep-drifts", parser, allow_negative=False,
        )
        try:
            print_bracket_creep_sweep(nominal, swing, months, drifts)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.plate_dome_sweep:
        dome_heights = parse_number_list(
            DEFAULT_DOME_HEIGHTS if args.dome_heights is None else args.dome_heights,
            "--dome-heights", parser, allow_negative=False,
        )
        if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 0:
            parser.exit(2, "INVALID: nominal pad_radius must be finite and positive for --plate-dome-sweep\n")
        print_plate_dome_sweep(nominal, dome_heights)
        return 0
    if args.rocker_pivot_offset_sweep:
        pivot_offsets = parse_number_list(
            DEFAULT_PIVOT_OFFSETS if args.pivot_offsets is None else args.pivot_offsets,
            "--pivot-offsets", parser,
        )
        print_rocker_pivot_offset_sweep(nominal, swing, pivot_offsets)
        return 0
    if args.vertical_offset_sweep:
        vertical_offsets = parse_number_list(
            DEFAULT_VERTICAL_OFFSETS if args.vertical_offsets is None else args.vertical_offsets,
            "--vertical-offsets", parser,
        )
        try:
            print_vertical_offset_sweep(nominal, swing, vertical_offsets)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.dome_vertical_sweep:
        dome_heights = parse_number_list(
            DEFAULT_DOME_HEIGHTS if args.dome_heights is None else args.dome_heights,
            "--dome-heights", parser, allow_negative=False,
        )
        vertical_offsets = parse_number_list(
            DEFAULT_VERTICAL_OFFSETS if args.vertical_offsets is None else args.vertical_offsets,
            "--vertical-offsets", parser,
        )
        try:
            print_dome_vertical_sweep(nominal, swing, dome_heights, vertical_offsets)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.command_lag_sweep:
        lag_fractions = parse_number_list(
            DEFAULT_LAG_FRACTIONS if args.lag_fractions is None else args.lag_fractions,
            "--lag-fractions", parser, allow_negative=False, maximum=1,
        )
        try:
            print_command_lag_sweep(nominal, swing, lag_fractions)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.arm_flex_sweep:
        deflections = parse_number_list(
            DEFAULT_FLEX_DEFLECTIONS if args.flex_deflections is None else args.flex_deflections,
            "--flex-deflections", parser, allow_negative=False,
        )
        try:
            print_arm_flex_sweep(nominal, swing, deflections)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.horn_flex_sweep:
        twists = parse_number_list(
            DEFAULT_HORN_TWISTS if args.horn_twists is None else args.horn_twists,
            "--horn-twists", parser, allow_negative=False,
        )
        try:
            print_horn_flex_sweep(nominal, swing, twists)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.worst_corner or args.monte_carlo:
        if swing != TUNED_SWING_MIN:
            parser.exit(2, f"INVALID: --worst-corner uses the fixed {TUNED_SWING_MIN:g} deg nominal swing\n")
        shaft_offsets = parse_number_list(DEFAULT_SHAFT_OFFSETS, "--shaft-offsets", parser)
        foam_tapes = parse_number_list(DEFAULT_FOAM_TAPES, "--foam-tapes", parser)
        plate_offsets = parse_number_list(DEFAULT_PLATE_OFFSETS, "--plate-offsets", parser)
        try:
            if args.monte_carlo:
                correlations = None
                if args.correlated_draws or args.shaft_tilt_correlations is not None:
                    correlations = parse_number_list(
                        (DEFAULT_SHAFT_TILT_CORRELATIONS if args.shaft_tilt_correlations is None
                         else args.shaft_tilt_correlations),
                        "--shaft-tilt-correlations", parser, minimum=-1, maximum=1,
                    )
                horn_tolerances = None
                tape_thicknesses = None
                if (args.tolerance_axes or args.horn_tolerances is not None
                        or args.tape_thicknesses is not None):
                    horn_tolerances = parse_number_list(
                        (DEFAULT_HORN_TOLERANCES if args.horn_tolerances is None
                         else args.horn_tolerances),
                        "--horn-tolerances", parser,
                    )
                    tape_thicknesses = parse_number_list(
                        (DEFAULT_TAPE_THICKNESSES if args.tape_thicknesses is None
                         else args.tape_thicknesses),
                        "--tape-thicknesses", parser, allow_negative=False,
                    )
                trim_offsets = None
                if args.rest_trim_mitigation:
                    trim_offsets = parse_number_list(
                        DEFAULT_REST_TRIMS if args.rest_trims is None else args.rest_trims,
                        "--rest-trims", parser,
                    )
                cancel_fraction_range = None
                if args.mc_cancel_fraction:
                    bounds = parse_number_list(
                        "0,100" if args.cancel_fraction_range is None else args.cancel_fraction_range,
                        "--cancel-fraction-range", parser, minimum=0, maximum=100,
                    )
                    if len(bounds) != 2:
                        parser.exit(2, "INVALID: --cancel-fraction-range needs exactly two "
                                       "comma-separated percent values LOW,HIGH\n")
                    cancel_fraction_range = (min(bounds), max(bounds))
                print_monte_carlo(nominal, shaft_offsets, foam_tapes, plate_offsets,
                                  correlations=correlations, trim_offsets=trim_offsets,
                                  cancel_fraction_range=cancel_fraction_range,
                                  delta_fractions=args.mc_delta_fractions,
                                  axis_ranking=args.mc_axis_ranking,
                                  horn_tolerances=horn_tolerances,
                                  tape_thicknesses=tape_thicknesses)
            else:
                print_worst_corner(nominal, shaft_offsets, foam_tapes, plate_offsets,
                                   axis_ranking=args.axis_ranking)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.torque_scale_sweep:
        scales = parse_number_list(
            DEFAULT_TORQUE_SCALE_SWEEP if args.torque_scales is None else args.torque_scales,
            "--torque-scales", parser, allow_negative=False, allow_zero=False,
        )
        try:
            print_torque_scale_sweep(nominal, swing, scales)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.rocker_stiffness_sweep:
        scales = parse_number_list(
            DEFAULT_ROCKER_STIFFNESS_SCALES if args.rocker_stiffness_scales is None else args.rocker_stiffness_scales,
            "--rocker-stiffness-scales", parser, allow_negative=False, allow_zero=False,
        )
        try:
            print_rocker_stiffness_sweep(nominal, swing, scales)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.travel_scale_sweep:
        scales = parse_number_list(
            DEFAULT_TRAVEL_SCALES if args.travel_scales is None else args.travel_scales,
            "--travel-scales", parser, allow_negative=False, allow_zero=False,
        )
        try:
            print_travel_scale_sweep(nominal, swing, scales)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.arm_radius_sweep:
        if not isfinite(nominal["pad_radius"]) or nominal["pad_radius"] <= 2:
            parser.exit(2, "INVALID: nominal pad_radius must be finite and greater than 2 mm for --arm-radius-sweep\n")
        print_arm_radius_sweep(nominal, swing)
        return 0
    if args.asymmetric_pad_radius_sweep:
        radius_diffs = parse_number_list(
            DEFAULT_RADIUS_DIFFS if args.radius_diffs is None else args.radius_diffs,
            "--radius-diffs", parser,
        )
        try:
            print_asymmetric_pad_radius_sweep(nominal, swing, radius_diffs)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.horn_tolerance_sweep:
        horn_tolerances = parse_number_list(
            DEFAULT_HORN_TOLERANCES if args.horn_tolerances is None else args.horn_tolerances,
            "--horn-tolerances", parser,
        )
        try:
            print_horn_tolerance_sweep(nominal, swing, horn_tolerances)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.plate_protrusion_sweep:
        plate_offsets = parse_number_list(
            DEFAULT_PLATE_OFFSETS if args.plate_offsets is None else args.plate_offsets,
            "--plate-offsets", parser,
        )
        try:
            print_plate_protrusion_sweep(nominal, swing, plate_offsets)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.felt_compression_sweep:
        print_felt_compression_sweep(nominal, swing)
        return 0
    if args.thickness_stack_sweep:
        tape_thicknesses = parse_number_list(
            (DEFAULT_THICKNESS_STACK_TAPES if args.tape_thicknesses is None
             else args.tape_thicknesses),
            "--tape-thicknesses", parser, allow_negative=False,
        )
        felt_thicknesses = parse_number_list(
            (DEFAULT_FELT_THICKNESSES if args.felt_thicknesses is None
             else args.felt_thicknesses),
            "--felt-thicknesses", parser, allow_negative=False,
        )
        try:
            print_thickness_stack_sweep(nominal, swing, tape_thicknesses, felt_thicknesses)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.seating_error_sweep:
        try:
            print_seating_error_sweep(nominal, swing)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.rest_trim_sweep:
        trim_offsets = parse_number_list(
            DEFAULT_REST_TRIMS if args.rest_trims is None else args.rest_trims,
            "--rest-trims", parser,
        )
        try:
            print_rest_trim_sweep(nominal, swing, trim_offsets)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.trim_offset_sweep:
        shaft_offsets = parse_number_list(
            DEFAULT_SHAFT_OFFSETS if args.shaft_offsets is None else args.shaft_offsets,
            "--shaft-offsets", parser,
        )
        trim_offsets = parse_number_list(
            DEFAULT_REST_TRIMS if args.rest_trims is None else args.rest_trims,
            "--rest-trims", parser,
        )
        try:
            print_trim_offset_sweep(nominal, swing, shaft_offsets, trim_offsets)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.spline_teeth_sweep:
        tooth_counts = parse_int_list(
            DEFAULT_SPLINE_TEETH if args.spline_teeth is None else args.spline_teeth,
            "--spline-teeth", parser, minimum=1,
        )
        try:
            print_spline_teeth_sweep(nominal, swing, tooth_counts)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.seating_fraction_sweep:
        fractions = parse_number_list(
            DEFAULT_SEATING_FRACTIONS if args.seating_fractions is None else args.seating_fractions,
            "--seating-fractions", parser, allow_negative=False, maximum=1,
        )
        shaft_offsets = parse_number_list(DEFAULT_SHAFT_OFFSETS, "--shaft-offsets", parser)
        foam_tapes = parse_number_list(DEFAULT_FOAM_TAPES, "--foam-tapes", parser, allow_negative=False)
        print_tols = parse_number_list(DEFAULT_PRINT_TOLS, "--print-tols", parser)
        torque_scales = parse_number_list(
            DEFAULT_TORQUE_SCALES, "--torque-scales", parser, allow_negative=False, allow_zero=False,
        )
        try:
            print_seating_fraction_sweep(
                nominal, swing, shaft_offsets, foam_tapes, print_tols, torque_scales, fractions,
            )
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0
    if args.tape_tolerance_sweep:
        tape_thicknesses = parse_number_list(
            DEFAULT_TAPE_THICKNESSES if args.tape_thicknesses is None else args.tape_thicknesses,
            "--tape-thicknesses", parser, allow_negative=False,
        )
        shaft_offsets = parse_number_list(DEFAULT_SHAFT_OFFSETS, "--shaft-offsets", parser)
        print_tols = parse_number_list(DEFAULT_PRINT_TOLS, "--print-tols", parser)
        torque_scales = parse_number_list(
            DEFAULT_TORQUE_SCALES, "--torque-scales", parser, allow_negative=False, allow_zero=False,
        )
        try:
            print_tape_tolerance_sweep(
                nominal, swing, shaft_offsets, print_tols, torque_scales, tape_thicknesses,
            )
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0

    if sweep_mode:
        shaft_offsets = parse_number_list(
            DEFAULT_SHAFT_OFFSETS if args.shaft_offsets is None else args.shaft_offsets,
            "--shaft-offsets", parser, allow_negative=True, allow_zero=True,
        )
        if args.spline_offset_sweep:
            try:
                print_spline_offset_sweep(nominal, swing, shaft_offsets)
            except ValueError as error:
                parser.exit(2, f"INVALID: {error}\n")
            return 0

        foam_tapes = parse_number_list(
            DEFAULT_FOAM_TAPES if args.foam_tapes is None else args.foam_tapes,
            "--foam-tapes", parser, allow_negative=False, allow_zero=True,
        )
        print_tols = parse_number_list(
            DEFAULT_PRINT_TOLS if args.print_tols is None else args.print_tols,
            "--print-tols", parser, allow_negative=True, allow_zero=True,
        )
        torque_scales = parse_number_list(
            DEFAULT_TORQUE_SCALES if args.torque_scales is None else args.torque_scales,
            "--torque-scales", parser, allow_negative=False, allow_zero=False,
        )
        rest_angle_offsets = parse_number_list(
            DEFAULT_REST_ANGLE_OFFSETS if args.rest_angle_offsets is None else args.rest_angle_offsets,
            "--rest-angle-offsets", parser, allow_negative=True, allow_zero=True,
        )
        try:
            if args.pad_tilt_sweep:
                print_pad_tilt_sweep(nominal, swing, shaft_offsets, foam_tapes, print_tols, torque_scales)
            elif args.inverse_tuning:
                print_inverse_tuning(nominal, shaft_offsets, foam_tapes, print_tols, torque_scales)
            else:
                print_sweep(nominal, swing, shaft_offsets, foam_tapes, print_tols, torque_scales,
                            rest_angle_offsets, show_rest=args.rest_angle_offsets is not None)
        except ValueError as error:
            parser.exit(2, f"INVALID: {error}\n")
        return 0

    d = positive("1" if args.delta is None else args.delta, "--delta", parser)
    dd = positive("1" if args.delta_deg is None else args.delta_deg, "--delta-deg", parser)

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
