# Offset mitigation study (Issue #216)

This study compares mounting choices using the geometry and sweep in
`tools/arm_sensitivity.py` (Issue #207). The comparison uses the existing
11–15 deg tuning window. The tool retains the unresolved 5.5 N force note from
[`LIGHT_SWITCH.md`](LIGHT_SWITCH.md).

## Same #207 sweep grid and baseline

The default `--sweep` grid is shaft-offset delta `{-1,0,+1} mm`, foam-tape
thickness `{0,0.5,1} mm`, print Y-tolerance `{-0.5,0,+0.5} mm`, and torque scale
`{0.8,1,1.2}` (81 rows). Target press depth is 1.75 mm into the out-tilted half
(11 deg nominal swing, target pad front Y = 8.45 mm).

At nominal (shaft offset 0, foam 0, print 0, rest offset 0, torque scale 1),
rest clearance is 2.62 mm (flat) / 1.42 mm (tilted), first touch is 4.60 deg,
required swing is 11.00 deg, and the wall-direction projection is 3.80 N.
Across the full 81-row grid the baseline required swing is
5.47-22.70 deg, with 27/81 rows inside 11-15 deg. With only the shaft offset
varied (+/-1 mm, other inputs nominal), required swing is 7.24-15.17 deg,
from 7.24 deg at +1 mm to 15.17 deg at -1 mm.

The fixed-setting tables show slices of the grid for tape and seating and the
full grid for rest angle. Each per-unit calculation starts with all 81 original
rows and applies an adjustment to the row's original values. The starting
shaft displacement in each row is `dx = -shaft_off + foam + print` (mm).
Every per-unit adjustment is zero at nominal. Counts use the unrounded
required swing.

## Option 1 - tape/shim thickness selection (existing `--foam-tapes`)

Each fixed thickness gives 27 rows across shaft offset, print tolerance and
torque scale.

| Tape/shim thickness (mm) | Required-swing range (deg) | Rows inside 11-15 | Swing with other inputs nominal (deg) |
|---:|---:|---:|---:|
| 0 | 5.47-17.47 | 9/27 | 11.00 |
| 0.5 | 7.24-19.95 | 9/27 | 13.02 |
| 1 | 9.08-22.70 | 9/27 | 15.17 |

Per-unit shim addition is `t = max(-dx, 0)`. Evaluate each original row
with `--foam-tapes` set to `foam + t`. The added thickness spans 0 to 1.5 mm
and the residual shaft displacement is `max(dx, 0)`.

## Option 2 - bracket seating variation (existing `--print-tols`)

Each fixed seating offset gives 27 rows across shaft offset, foam thickness
and torque scale.

| Seating offset (mm) | Required-swing range (deg) | Rows inside 11-15 | Swing with other inputs nominal (deg) |
|---:|---:|---:|---:|
| -0.5 | 5.47-17.47 | 9/27 | 9.08 |
| 0 | 7.24-19.95 | 9/27 | 11.00 |
| +0.5 | 9.08-22.70 | 9/27 | 13.02 |

The seating adjustment that cancels the full displacement is `s = -dx`.
Evaluate each original row with `--print-tols` set to `print + s`.
An illustrative adjustment limited to +/-0.5 mm clips `s` before adding it
to `print` and leaves a residual displacement of -1.0 to +2.0 mm.

## Option 3 - rest-angle offset (new sweep option `--rest-angle-offsets`)

The sweep can offset the existing CAD `spoke_angle` in degrees
(`--sweep --rest-angle-offsets DEG,...`, default 0). On the
model's 0–180 deg cosine branch, positive offsets increase rest clearance
and shift required swing by the same number of degrees. The model treats the
offset as continuous.

Each fixed rest-angle offset uses all 81 rows of the #207 grid.

| Rest-angle offset (deg) | Required-swing range (deg) | Rows inside 11-15 |
|---:|---:|---:|
| -2 | 3.47-20.70 | 27/81 |
| -1 | 4.47-21.70 | 27/81 |
| 0 | 5.47-22.70 | 27/81 |
| +1 | 6.47-23.70 | 27/81 |
| +2 | 7.47-24.70 | 24/81 |

For each original row, the per-unit rest-angle offset is
`r = 11 - required_swing(dx)`, using the unrounded baseline swing. With other
inputs nominal, the +1 mm shaft-offset case takes +3.76 deg and the -1 mm
case takes -4.17 deg.

## Per-unit results (81 rows per option)

| Option | Adjustment span | Required swing (deg) | Rows inside 11–15 deg | Rest clearance flat / tilted (mm) |
|---|---:|---:|---:|---:|
| Added tape/shim | 0 to +1.5 mm | 11.00–22.70 | 48/81 | 2.62–5.12 / 1.42–3.92 |
| Bracket seating, full cancellation | -2.5 to +1.5 mm | 11.00 | 81/81 | 2.62 / 1.42 |
| Bracket seating limited to +/-0.5 mm | -0.5 to +0.5 mm | 7.24–19.95 | 51/81 | 1.62–4.62 / 0.42–3.42 |
| Rest-angle offset | -11.70 to +5.53 deg | 11.00 | 81/81 | 1.77–2.97 / 0.57–1.77 |

For the +/-1 mm shaft-offset cases with other inputs nominal, the baseline
spans 7.24–15.17 deg. Added tape gives 11.00–15.17 deg and limited seating gives
9.08–13.02 deg. Seating with full cancellation and the per-unit rest-angle
offset each give 11.00 deg.

### Reproduce the fixed sweeps

    python3 tools/arm_sensitivity.py --sweep
    python3 tools/arm_sensitivity.py --sweep --foam-tapes 0.5
    python3 tools/arm_sensitivity.py --sweep --print-tols=-0.5
    python3 tools/arm_sensitivity.py --sweep --rest-angle-offsets -1,0,1
