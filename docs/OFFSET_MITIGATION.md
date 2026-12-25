# Offset mitigation study (Issue #216)

Descriptive only. This compares simple mounting choices using the geometry and
sweep already in `tools/arm_sensitivity.py` (Issue #207). No option is selected
here; no CAD, firmware, tuning range or acceptance criterion is changed. Force
figures are untouched and are not used to rank the options; the unresolved
5.5 N note in `docs/LIGHT_SWITCH.md` is not reconciled.

## Same #207 sweep grid and baseline

The default `--sweep` grid is shaft-offset delta `{-1,0,+1} mm`, foam-tape
thickness `{0,0.5,1} mm`, print Y-tolerance `{-0.5,0,+0.5} mm`, and torque scale
`{0.8,1,1.2}` (81 rows). Target press depth is 1.75 mm into the out-tilted half
(11 deg nominal swing, target pad front Y = 8.45 mm).

The nominal row is unchanged: shaft offset 0, foam 0, print 0, rest offset 0,
torque scale 1 gives rest clearance 2.62 mm (flat) / 1.42 mm (tilted), first
touch 4.60 deg, required swing 11.00 deg (inside 11-15 deg), wall-direction
projection 3.80 N. Across the full 81-row grid the baseline required swing is
5.47-22.70 deg, with 27/81 rows inside 11-15 deg. With only the shaft offset
varied (+/-1 mm, other inputs nominal), required swing is 7.24-15.17 deg
(+1 mm gives 7.24 deg; -1 mm gives 15.17 deg).

A fixed translation of the grid cannot compress its 17.22 deg spread (or the
7.93 deg +/-1 mm shaft-offset spread) into the 4 deg window: it only shifts the
range. The tables below therefore show both fixed selections and per-unit
selections that are zero at the nominal case.

## Option 1 - tape/shim thickness selection (existing `--foam-tapes`)

Fixed selection (the swept foam axis is fixed at the chosen thickness; the
remaining shaft-offset x print-tolerance x torque grid is 27 rows per value):

| Selected tape/shim (mm) | Required-swing range (deg) | Rows inside 11-15 | Nominal row swing (deg) |
|---:|---:|---:|---:|
| 0 | 5.47-17.47 | 9/27 | 11.00 |
| 0.5 | 7.24-19.95 | 9/27 | 13.02 |
| 1 | 9.08-22.70 | 9/27 | 15.17 |

Per-unit selection from `--foam-tapes`, zero at nominal: measure the non-tape
offset `base = -shaft_off + print` (mm) and select total thickness
`t = max(-base, 0)`, cancelling only offsets that put the shaft too close to
the wall. Over the same shaft-offset x print x torque grid (foam determined by
the rule), selected thickness spans 0 to 1.5 mm, required swing spans
11.00-17.47 deg, and rest clearances span 2.62-4.12 mm (flat) /
1.42-2.92 mm (tilted). Positive effective offsets cannot be cancelled by a
non-negative shim, so the too-far cases remain above 15 deg. On the +/-1 mm
shaft-offset cases with other inputs nominal, this gives 11.00-15.17 deg (the
+1 mm case becomes 11.00 deg; the -1 mm case stays 15.17 deg).

## Option 2 - bracket seating variation (existing `--print-tols`)

Fixed selection (the swept print/seating axis is fixed at the chosen offset;
the remaining shaft-offset x foam-tape x torque grid is 27 rows per value):

| Selected seating offset (mm) | Required-swing range (deg) | Rows inside 11-15 | Nominal row swing (deg) |
|---:|---:|---:|---:|
| -0.5 | 5.47-17.47 | 9/27 | 9.08 |
| 0 | 7.24-19.95 | 9/27 | 11.00 |
| +0.5 | 9.08-22.70 | 9/27 | 13.02 |

Per-unit selection via `--print-tols`, zero at nominal: measure the non-seating
offset `base = -shaft_off + foam` (mm) and select seating offset `s = -base`.
Over the same shaft-offset x foam x torque grid, the required seating offset
spans -2.0 to +1.0 mm and required swing is 11.00-11.00 deg for every row; rest
clearances stay at the nominal 2.62 mm (flat) / 1.42 mm (tilted). If seating is
instead limited to the default +/-0.5 mm range, clipping `s` to +/-0.5 mm leaves
a residual -0.5 to +1.5 mm offset and a required-swing range of 9.08-17.47 deg
(54/81 of the original grid rows).

## Option 3 - rest-angle offset (new sweep option `--rest-angle-offsets`)

The tool now accepts comma-separated rest-angle offsets in degrees added to the
CAD `spoke_angle` (`--sweep --rest-angle-offsets DEG,...`; default 0, and the
default output without the option is unchanged). Positive offsets move the
pads farther from the wall at rest and increase required swing 1:1. This is a
model-only adjustment; arm mounting/horn/index granularity is not modelled.

Fixed selection over the full 81-row grid (all #207 axes swept):

| Rest-angle offset (deg) | Required-swing range (deg) | Rows inside 11-15 |
|---:|---:|---:|
| -2 | 3.47-20.70 | 27/81 |
| -1 | 4.47-21.70 | 27/81 |
| 0 | 5.47-22.70 | 27/81 |
| +1 | 6.47-23.70 | 27/81 |
| +2 | 7.47-24.70 | 24/81 |

Per-unit selection, zero at nominal: for each row's effective shaft offset
`dx = -shaft_off + foam + print`, choose the rest-angle offset
`r = 11 - required_swing(dx)` so the row reaches the 1.75 mm target at 11 deg.
Over the full 81-row grid, `r` spans -11.70 to +5.53 deg, required swing is
11.00-11.00 deg for every row, and rest clearances stay positive at 1.77-2.97 mm
(flat) / 0.57-1.77 mm (tilted). On the +/-1 mm shaft-offset cases with other
inputs nominal, +1 mm needs +3.76 deg and -1 mm needs -4.17 deg to return to
11.00 deg.

## Per-option summary (per-unit selections, zero at nominal)

| Option | Adjustment span across grid | Required-swing range (deg) | Rest clearance flat / tilted (mm) |
|---|---:|---:|---:|
| Tape/shim selection (`--foam-tapes`) | 0 to +1.5 mm | 11.00-17.47 | 2.62-4.12 / 1.42-2.92 |
| Bracket seating (`--print-tols`, unlimited) | -2.0 to +1.0 mm | 11.00-11.00 | 2.62 / 1.42 |
| Bracket seating limited to +/-0.5 mm | -0.5 to +0.5 mm | 9.08-17.47 | 2.12-4.12 / 0.92-2.92 |
| Rest-angle offset (`--rest-angle-offsets`) | -11.70 to +5.53 deg | 11.00-11.00 | 1.77-2.97 / 0.57-1.77 |

For the +/-1 mm shaft-offset cases at other inputs nominal: baseline is
7.24-15.17 deg; per-unit tape selection gives 11.00-15.17 deg; per-unit bracket
seating and per-unit rest-angle offset each give 11.00-11.00 deg. This is a
descriptive comparison of the model, not a measurement or a chosen design.

Reproduce fixed sweeps with, for example:

    python3 tools/arm_sensitivity.py --sweep
    python3 tools/arm_sensitivity.py --sweep --foam-tapes 0.5
    python3 tools/arm_sensitivity.py --sweep --print-tols=-0.5
    python3 tools/arm_sensitivity.py --sweep --rest-angle-offsets -1,0,1
