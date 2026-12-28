# Offset mitigation study (Issue #216)

This study compares mounting choices using the geometry and sweep in
`tools/arm_sensitivity.py` (Issue #207). The comparison uses the existing
11–15 deg tuning window. The tool retains the unresolved 5.5 N force note from
[`LIGHT_SWITCH.md`](LIGHT_SWITCH.md).

See the [U6 bench study links in the session runbook](SESSION_RUNBOOK.md#bench-study-results) for the tuning table and related studies, including rocker stiffness, servo torque scale, the worst-case corner summary, the per-axis contribution ranking, printed arm flex, servo command lag, rocker pivot offset, wall plate dome, adhesive bracket creep, the unmitigated Monte Carlo distribution, the mitigated Monte Carlo variant, the correlated Monte Carlo variant, the extended Monte Carlo variant (horn and tape tolerance axes), servo horn torsional flex, asymmetric pad radius, vertical centre offset, seating-cancellation fraction, combined plate dome and vertical centre offset, horn length tolerance, adhesive tape thickness tolerance, combined foam tape and pad felt thickness, servo rest-angle trim, horn spline tooth count, combined rest-angle trim and shaft offset, the rest-angle trim mitigation Monte Carlo view, the Monte Carlo per-axis contribution ranking, and the per-unit seating-cancellation fraction Monte Carlo view.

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

## Bench tuning margins (Issue #235)

For each candidate `LIGHT_PRESS_DELTA_DEG`, subtract the sweep's `touch (deg)`
or `req (deg)` from the candidate swing. First touch is pad contact with the
out-tilted rocker half. Full press is the sweep's fixed 1.75 mm target depth
at the 11 deg nominal swing. All margins below are in degrees. Positive
values give swing beyond the threshold, negative values give the shortfall,
and zero is the threshold. Values are rounded after subtraction.

| Candidate swing (deg) | #207 grid first-touch margin | #207 grid full-press margin | Nominal touch / full press | 1.00 mm foam touch / full press | 0.50 mm foam touch / full press | 0.25 mm foam touch / full press |
|---:|---:|---:|---:|---:|---:|---:|
| 11 | -3.06 to +11.26 | -11.70 to +5.53 | +6.40 / 0.00 | +2.87 / -4.17 | +4.67 / -2.02 | +5.54 / -1.00 |
| 12 | -2.06 to +12.26 | -10.70 to +6.53 | +7.40 / +1.00 | +3.87 / -3.17 | +5.67 / -1.02 | +6.54 / +0.00 |
| 13 | -1.06 to +13.26 | -9.70 to +7.53 | +8.40 / +2.00 | +4.87 / -2.17 | +6.67 / -0.02 | +7.54 / +1.00 |
| 14 | -0.06 to +14.26 | -8.70 to +8.53 | +9.40 / +3.00 | +5.87 / -1.17 | +7.67 / +0.98 | +8.54 / +2.00 |
| 15 | +0.94 to +15.26 | -7.70 to +9.53 | +10.40 / +4.00 | +6.87 / -0.17 | +8.67 / +1.98 | +9.54 / +3.00 |

- The ranges cover all 81 original rows at zero rest-angle offset. Torque
  scale affects only force projection. Both ranges have their low end at
  (shaft offset, foam, print tolerance) = (-1, 1, +0.5) mm and their high end
  at (+1, 0, -0.5) mm. At the latter corner, first touch is -0.26 deg,
  meaning the pad is already past the face at rest in the model.
- The nominal column also applies to all eight [#220 corners](#combined-variation-at-the-grid-corners-issue-220)
  after the [#216 full seating adjustment](#option-2---bracket-seating-variation-existing---print-tols).
  Each fixed [rest-angle offset](#option-3---rest-angle-offset-new-sweep-option---rest-angle-offsets)
  from #216 shifts both margins by the negative of the offset.
- The [#228 foam cases](#foam-compression-with-ageing-issue-228) use zero
  shaft, print and rest-angle offsets and torque scale 1. The nominal case
  uses 0 mm foam. The 0.25 mm foam case at 12 deg has a positive full-press
  margin that rounds to +0.00 deg.

Use `python3 tools/arm_sensitivity.py --sweep --swing 11` for the full grid
and the sweep commands below for the corner and foam cases. The table uses
the unrounded thresholds from `sweep_rows` with the target held at the nominal
11 deg swing for every candidate.

### Inverse tuning view (Issue #258)

Run `python3 tools/arm_sensitivity.py --inverse-tuning` to list the integer
`LIGHT_PRESS_DELTA_DEG` values from 11 to 15 with non-negative first-touch
and full-press margins for each of the 81 grid rows. The report also lists
the nominal case, the eight corners after full seating cancellation, and
the three foam-ageing cases. It uses the same unrounded thresholds and
fixed target depth as the table above. `none` means no candidate has both
margins non-negative.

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

## Combined variation at the grid corners (Issue #220)

Across the eight shaft-offset, foam-thickness and print-tolerance corners,
required swing is **5.47–22.70 deg** without seating adjustment and
**11.00–11.00 deg** with full seating cancellation. The calculation uses
the same nominal 1.75 mm target depth and zero rest-angle offset. Torque
scale is held at 1 because it affects force projection only.

| Shaft offset (mm) | Foam (mm) | Print tolerance (mm) | Unadjusted shaft displacement (mm) | Seating adjustment (mm) | Required swing without cancellation (deg) | Required swing with cancellation (deg) |
|---:|---:|---:|---:|---:|---:|---:|
| -1 | 0 | -0.5 | +0.5 | -0.5 | 13.02 | 11.00 |
| -1 | 0 | +0.5 | +1.5 | -1.5 | 17.47 | 11.00 |
| -1 | 1 | -0.5 | +1.5 | -1.5 | 17.47 | 11.00 |
| -1 | 1 | +0.5 | +2.5 | -2.5 | **22.70** | 11.00 |
| +1 | 0 | -0.5 | -1.5 | +1.5 | **5.47** | 11.00 |
| +1 | 0 | +0.5 | -0.5 | +0.5 | 9.08 | 11.00 |
| +1 | 1 | -0.5 | -0.5 | +0.5 | 9.08 | 11.00 |
| +1 | 1 | +0.5 | +0.5 | -0.5 | 13.02 | 11.00 |

At nominal (0 mm for all three inputs), the seating adjustment is 0 mm
and both required swings are 11.00 deg.

### Reproduce the corner results

Run from the repository root and read the `req (deg)` column. The first
command sweeps the eight original corners. For full cancellation, substitute
`print + s = shaft_off - foam` into `--print-tols` as in the next four commands.
Each of those commands covers both original print-tolerance endpoints for
its shaft-offset and foam pair.

    python3 tools/arm_sensitivity.py --sweep --shaft-offsets=-1,1 --foam-tapes 0,1 --print-tols=-0.5,0.5 --torque-scales 1
    python3 tools/arm_sensitivity.py --sweep --shaft-offsets=-1 --foam-tapes 0 --print-tols=-1 --torque-scales 1
    python3 tools/arm_sensitivity.py --sweep --shaft-offsets=-1 --foam-tapes 1 --print-tols=-2 --torque-scales 1
    python3 tools/arm_sensitivity.py --sweep --shaft-offsets=1 --foam-tapes 0 --print-tols=1 --torque-scales 1
    python3 tools/arm_sensitivity.py --sweep --shaft-offsets=1 --foam-tapes 1 --print-tols=0 --torque-scales 1

## Foam compression with ageing (Issue #228)

The sweep uses 1.0 mm as the assumed new foam thickness. The compressed
thicknesses of 0.50 mm and 0.25 mm are analysis inputs, not measurements.
Only `--foam-tapes` varies. Shaft-offset delta, print Y-tolerance and
rest-angle offset are zero, and torque scale is 1. Required swing reaches
the same nominal 1.75 mm press depth into the out-tilted half. The 0 mm
row is the existing no-foam nominal reference.

| Foam thickness (mm) | Shaft distance from wall (mm) | Required swing (deg) | Flat face rest clearance (mm) | Out-tilted half rest clearance (mm) |
|---:|---:|---:|---:|---:|
| 0 (nominal) | 37.00 | 11.00 | 2.62 | 1.42 |
| 1.00 (assumed new) | 38.00 | 15.17 | 3.62 | 2.42 |
| 0.50 | 37.50 | 13.02 | 3.12 | 1.92 |
| 0.25 | 37.25 | 12.00 | 2.87 | 1.67 |

From 1.00 mm to 0.50 mm, required swing decreases by 2.15 deg and both
rest clearances decrease by 0.50 mm. From 1.00 mm to 0.25 mm, required
swing decreases by 3.17 deg and both clearances decrease by 0.75 mm.

```sh
python3 tools/arm_sensitivity.py --sweep --swing 11 --shaft-offsets 0 \
  --foam-tapes 0,1.0,0.5,0.25 --print-tols 0 --torque-scales 1 \
  --rest-angle-offsets 0
```

## Adhesive tape thickness tolerance (Issue #424)

```sh
python3 tools/arm_sensitivity.py --tape-tolerance-sweep
```

The 0.8, 0.9, 1.0, 1.1 and 1.2 mm tape thicknesses are stated analysis inputs
framed as a ±0.2 mm (±20%) manufacturing tolerance band around the nominal
1 mm foam tape case, not measurements. This axis models nominal-tape
thickness variation as supplied, distinct from the
[`#228` foam ageing axis](#foam-compression-with-ageing-issue-228)
(which models progressive compression down to 0.50 and 0.25 mm).

Each stated thickness shifts `shaft_y` away from the wall by `+tape`
(`effective shaft_y = shaft_y - shaft_off + tape + print`). The single-point
columns hold shaft offset, print tolerance and rest-angle offset at zero with
nominal torque. The grid columns evaluate each fixed tape thickness across
the 27-row `#207` slice (shaft-offset delta `{-1, 0, +1} mm`, print
Y-tolerance `{-0.5, 0, +0.5} mm`, torque scale `{0.8, 1, 1.2}`) with zero
rest-angle offset and the nominal 1.75 mm press depth target from the 11°
reference swing.

| Tape thickness input (mm) | Shaft distance from wall (mm) | Flat rest (mm) | Tilted rest (mm) | First touch (deg) | Required swing (deg) | 27-row grid swing (deg) | In 11–15 deg window |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.8 | 37.80 | 3.42 | 2.22 | 7.40 | 14.29 | 8.33–21.56 | 9/27 (33.33%) |
| 0.9 | 37.90 | 3.52 | 2.32 | 7.76 | 14.73 | 8.70–22.12 | 9/27 (33.33%) |
| 1 | 38.00 | 3.62 | 2.42 | 8.13 | 15.17 | 9.08–22.70 | 9/27 (33.33%) |
| 1.1 | 38.10 | 3.72 | 2.52 | 8.50 | 15.62 | 9.45–23.29 | 9/27 (33.33%) |
| 1.2 | 38.20 | 3.82 | 2.62 | 8.87 | 16.07 | 9.84–23.89 | 9/27 (33.33%) |

At the nominal 1 mm point, all figures match the existing foam-case tables:
38.00 mm shaft distance, 3.62 mm flat rest clearance, 2.42 mm out-tilted rest
clearance, 8.13° first touch and 15.17° required swing from `#228` / `#235`,
plus 9.08°–22.70° required swing and 9/27 (33.33%) inside 11–15° from
[Option 1](#option-1---tapeshim-thickness-selection-existing---foam-tapes).
Across the 0.8–1.2 mm band, single-point required swing spans 14.29°–16.07°
(a 1.78° range) and crosses the 15° top of the existing 11–15° tuning window
between 0.9 mm (14.73°) and 1.0 mm (15.17°), while the 27-row grid range
shifts from 8.33°–21.56° to 9.84°–23.89°. The in-window fraction stays 9/27
(33.33%) at all five stated points because the `(shaft_off=0, print=0)`
combinations exit above 15° just below 1 mm while the `(shaft_off=+1, print=0)`
combinations enter at 11.00° at 1 mm (between roughly 0.96 and 1.00 mm the
count briefly dips to 6/27, or 22.22%). In-window counts use unrounded
required swings. Use `--tape-thicknesses MM,...` to supply other nonnegative
analysis inputs and `--swing DEG` to change the nominal press-depth target
(past nominal first touch up to the nominal spoke angle).

## Arm pad felt compression (Issue #261)

```sh
python3 tools/arm_sensitivity.py --felt-compression-sweep
```

The sweep applies the same felt thickness to both arm pads. The 2.0 mm
nominal felt and the 1.5 mm and 1.0 mm compressed cases are analysis inputs.
The model adds felt thickness to the 5 mm CAD pad disc radius. It holds the
shaft, spokes, bracket stackup and torque at nominal values. As the felt
thins, the pad surface moves away from the wall, so both rest clearances
increase. Thinning bracket foam has the opposite effect on clearance
because it moves the shaft toward the wall.

| Felt (mm) | Effective pad radius (mm) | Flat rest clearance (mm) | Out-tilted rest clearance (mm) | First touch (deg) | Required swing (deg) | Wall-directed projection (N) |
|---:|---:|---:|---:|---:|---:|---:|
| 2.0 | 7.00 | 2.62 | 1.42 | 4.60 | 11.00 | 3.80 |
| 1.5 | 6.50 | 3.12 | 1.92 | 6.33 | 13.02 | 3.60 |
| 1.0 | 6.00 | 3.62 | 2.42 | 8.13 | 15.17 | 3.38 |

First touch is measured from rest to the out-tilted half. Required swing
reaches the same 1.75 mm target press depth in each row. Use `--swing DEG`
to set the target depth from a different swing with nominal felt. The
wall-directed projection is `T/R * sin(phi)` at the required swing, where
`R` is the spoke length and `phi` is the spoke angle from the wall-pointing
direction. Thinner felt requires more swing, which reduces `phi` and the
projection.

## Combined foam tape and pad felt thickness (Issue #440)

```sh
python3 tools/arm_sensitivity.py --thickness-stack-sweep
```

This combined sweep pairs the stated foam tape thickness analysis inputs
(0, 0.25, 0.5, 0.8, 0.9, 1, 1.1 and 1.2 mm spanning the `#228` foam ageing
axis and the `#424` ±0.2 mm tape tolerance band around 1 mm) with the stated
remaining arm pad felt thickness analysis inputs (2.0, 1.5 and 1.0 mm from
`#261`) at nominal arm and bracket geometry (`shaft_y` 37 mm, `spoke_angle`
45°, `pad_radius` 26 mm, `pad_r` 5 mm, zero shaft offset, print tolerance
and rest-angle offset, and nominal 1.8 kg cm torque). Neither axis is a
measurement.

Bracket foam tape shifts `shaft_y` away from the wall by `+tape`, while pad
felt compression reduces effective pad radius (`pad_r + felt`) by
`2.0 − felt`, also shifting the pad surface away from the wall. Both changes
add linearly to the net wall-normal clearance shift
(`net shift = tape + (2.0 − felt)`), so flat and out-tilted rest clearances
both increase by that exact sum. Required swing reaches the same nominal
1.75 mm press depth into the out-tilted half from the 11° reference swing.
Across the default thickness inputs, required swing grows super-linearly
with net shift because `cos(phi)` flattens as `phi` decreases toward zero.

| Tape input (mm) | Felt input (mm) | Net shift (mm) | Flat rest (mm) | Tilted rest (mm) | First touch (deg) | Required swing (deg) | Swing delta (deg) | Wall-directed projection (N) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 2 | 0.00 | 2.62 | 1.42 | 4.60 | 11.00 | 0.00 | 3.80 |
| 0 | 1.5 | 0.50 | 3.12 | 1.92 | 6.33 | 13.02 | 2.02 | 3.60 |
| 0 | 1 | 1.00 | 3.62 | 2.42 | 8.13 | 15.17 | 4.17 | 3.38 |
| 0.25 | 2 | 0.25 | 2.87 | 1.67 | 5.46 | 12.00 | 1.00 | 3.70 |
| 0.25 | 1.5 | 0.75 | 3.37 | 2.17 | 7.22 | 14.08 | 3.08 | 3.49 |
| 0.25 | 1 | 1.25 | 3.87 | 2.67 | 9.06 | 16.30 | 5.30 | 3.26 |
| 0.5 | 2 | 0.50 | 3.12 | 1.92 | 6.33 | 13.02 | 2.02 | 3.60 |
| 0.5 | 1.5 | 1.00 | 3.62 | 2.42 | 8.13 | 15.17 | 4.17 | 3.38 |
| 0.5 | 1 | 1.50 | 4.12 | 2.92 | 10.01 | 17.47 | 6.47 | 3.14 |
| 0.8 | 2 | 0.80 | 3.42 | 2.22 | 7.40 | 14.29 | 3.29 | 3.47 |
| 0.8 | 1.5 | 1.30 | 3.92 | 2.72 | 9.25 | 16.53 | 5.53 | 3.24 |
| 0.8 | 1 | 1.80 | 4.42 | 3.22 | 11.18 | 18.93 | 7.93 | 2.98 |
| 0.9 | 2 | 0.90 | 3.52 | 2.32 | 7.76 | 14.73 | 3.73 | 3.42 |
| 0.9 | 1.5 | 1.40 | 4.02 | 2.82 | 9.63 | 16.99 | 5.99 | 3.19 |
| 0.9 | 1 | 1.90 | 4.52 | 3.32 | 11.58 | 19.44 | 8.44 | 2.93 |
| 1 | 2 | 1.00 | 3.62 | 2.42 | 8.13 | 15.17 | 4.17 | 3.38 |
| 1 | 1.5 | 1.50 | 4.12 | 2.92 | 10.01 | 17.47 | 6.47 | 3.14 |
| 1 | 1 | 2.00 | 4.62 | 3.42 | 11.98 | 19.95 | 8.95 | 2.87 |
| 1.1 | 2 | 1.10 | 3.72 | 2.52 | 8.50 | 15.62 | 4.62 | 3.33 |
| 1.1 | 1.5 | 1.60 | 4.22 | 3.02 | 10.39 | 17.95 | 6.95 | 3.09 |
| 1.1 | 1 | 2.10 | 4.72 | 3.52 | 12.38 | 20.48 | 9.48 | 2.82 |
| 1.2 | 2 | 1.20 | 3.82 | 2.62 | 8.87 | 16.07 | 5.07 | 3.28 |
| 1.2 | 1.5 | 1.70 | 4.32 | 3.12 | 10.78 | 18.43 | 7.43 | 3.04 |
| 1.2 | 1 | 2.20 | 4.82 | 3.62 | 12.80 | 21.02 | 10.02 | 2.76 |

The `0 mm` tape edge matches `#261` (`--felt-compression-sweep`), and the
nominal `2 mm` felt edge matches `#228` foam ageing (`0`, `0.25`, `0.5`,
`1 mm`) and `#424` tape tolerance (`0.8`, `0.9`, `1`, `1.1`, `1.2 mm`)
single-point results. From the favourable reach end (`0 mm` tape, `2 mm`
felt: `2.62 mm` flat, `1.42 mm` tilted, `11.00°` required swing) to the
adverse end (`1.2 mm` tape, `1 mm` felt: `4.82 mm` flat, `3.62 mm` tilted,
`21.02°` required swing), rest clearances increase by `+2.20 mm` (`+1.20 mm`
from tape plus `+1.00 mm` from felt compression, exact linear stacking),
while required swing increases by `+10.02°` — `+0.78°` more than the
`9.24°` sum of the single-axis increases (`+5.07°` from `1.2 mm` tape alone
and `+4.17°` from `1.0 mm` felt compression alone). At the nominal `1 mm`
foam case (`#228` new foam + `#261` `1.0 mm` felt), the two `+1.00 mm`
shifts stack to `+2.00 mm` rest clearance and `19.95°` required swing
(`+8.95°`, `+0.61°` above the `8.34°` linear sum), and across the `#424`
`0.8–1.2 mm` band with `2.0–1.0 mm` felt, required swing spans `14.29°–21.02°`
(`+6.72°` combined vs `+1.77°` tape and `+4.64°` felt alone, `+0.31°`
nonlinear stacking). Conversely, simultaneous ageing of bracket foam and arm
felt acts in opposite directions: compressing 1.0 mm foam to 0.5 mm while
compressing 2.0 mm felt to 1.5 mm cancels out at the same `+1.00 mm` net
shift and `15.17°` required swing. Use `--tape-thicknesses MM,...`
(nonnegative), `--felt-thicknesses MM,...` (nonnegative), and `--swing DEG`
(past nominal first touch up to the nominal spoke angle) to evaluate other
analysis inputs.

## Rest-angle seating error (Issue #247)

The arm is rotated on the horn at servo rest while shaft offset, foam, print
stackup and torque stay nominal. The grid runs from −3° to +3° in 1° steps.
A positive error adds to the upper spoke's angle from the wall-pointing
direction and subtracts from the lower spoke's angle. The upper pad gains
rest clearance and needs more swing, while the lower pad loses clearance
and needs less swing. Negative errors reverse the roles of the pads.

```sh
python3 tools/arm_sensitivity.py --seating-error-sweep
```

At the default target of 1.75 mm into the out-tilted half, both pads need
11° of swing with zero error. At +3°, the upper pad has 3.60 mm flat and
2.40 mm out-tilted clearance and needs 14° of swing. The lower pad has
1.68 mm flat and 0.48 mm out-tilted clearance and needs 8°. For this fixed
target, every nonzero error in the grid takes one pad below the existing
11–15° tuning range. Use `--swing DEG` to set the nominal target depth
for both pads.

## Servo rest-angle trim (Issue #448)

```sh
python3 tools/arm_sensitivity.py --rest-trim-sweep
```

The −3°, −2°, −1°, 0°, +1°, +2° and +3° trim offsets around the 90° servo rest
angle (87°–93°) are stated analysis inputs framed as a deliberate servo
rest-angle trim, not measurements. This axis models an intentional trim of the
nominal 90° rest command at nominal arm and bracket geometry (`shaft_y` 37 mm,
`spoke_angle` 45°, `pad_radius` 26 mm, `pad_r` 5 mm, felt 2 mm, zero shaft,
foam and print offsets, and nominal torque), distinct from the
[`#247` rest-angle seating error axis](#rest-angle-seating-error-issue-247)
(which models an unintended arm-on-horn seating error).

In the model, a positive trim increases the servo rest angle above 90°, adding
the trim angle to the upper spoke's angle from the wall-pointing direction and
subtracting it from the lower spoke's angle. The upper pad moves away from the
wall at rest and needs more swing, while the lower pad moves toward the wall
and needs less swing; negative trims swap the upper and lower pads (the
physical upper/lower direction depends on horn mounting). First touch is at
each pad's out-tilted half, and required swing targets the nominal 1.75 mm
press depth from the 11° reference swing, measured from the trimmed rest
position toward the wall.

| Trim input (deg) | Rest angle (deg) | Upper flat rest (mm) | Upper tilted rest (mm) | Upper first touch (deg) | Upper required swing (deg) | Lower flat rest (mm) | Lower tilted rest (mm) | Lower first touch (deg) | Lower required swing (deg) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| −3 | 87.00 | 1.68 | 0.48 | 1.60 | 8.00 | 3.60 | 2.40 | 7.60 | 14.00 |
| −2 | 88.00 | 1.98 | 0.78 | 2.60 | 9.00 | 3.27 | 2.07 | 6.60 | 13.00 |
| −1 | 89.00 | 2.30 | 1.10 | 3.60 | 10.00 | 2.94 | 1.74 | 5.60 | 12.00 |
| 0 | 90.00 | 2.62 | 1.42 | 4.60 | 11.00 | 2.62 | 1.42 | 4.60 | 11.00 |
| +1 | 91.00 | 2.94 | 1.74 | 5.60 | 12.00 | 2.30 | 1.10 | 3.60 | 10.00 |
| +2 | 92.00 | 3.27 | 2.07 | 6.60 | 13.00 | 1.98 | 0.78 | 2.60 | 9.00 |
| +3 | 93.00 | 3.60 | 2.40 | 7.60 | 14.00 | 1.68 | 0.48 | 1.60 | 8.00 |

At 0° trim (90.00° rest angle), both pads match the existing nominal figures
(2.62 mm flat rest clearance, 1.42 mm out-tilted rest clearance, 4.60° first
touch and 11.00° required swing). Across the ±3° trim band, first touch shifts
1:1 with trim from 1.60° to 7.60° and required swing shifts 1:1 from 8.00° to
14.00°, while flat rest clearance spans 1.68–3.60 mm and out-tilted rest
clearance spans 0.48–2.40 mm. Because trimming the servo rest angle moves both
spokes together in opposite directions relative to the wall, any nonzero trim
gains rest clearance and required swing on one pad while narrowing clearance
and required swing on the other. Use `--rest-trims DEG,...` to supply other
analysis inputs (keeping both spokes on the modelled 0–180° cosine branch,
i.e. −45° to +45° at nominal `spoke_angle` 45°) and `--swing DEG` to change
the nominal press-depth target (past nominal first touch up to the nominal
spoke angle). Beyond the default band, at ±4° (86°/94°) the farther pad
reaches the 15.00° top of the existing 11–15° tuning window while the closer
pad narrows to 0.18 mm out-tilted clearance (0.60° first touch), and past
±4.60° the closer pad loses positive out-tilted rest clearance.

## Combined rest-angle trim and shaft offset (Issue #464)

```sh
python3 tools/arm_sensitivity.py --trim-offset-sweep
```

This combined sweep pairs the stated shaft-offset deltas (−1, 0 and +1 mm
from the CAD `shaft_offset_y` of 5.2 mm in `#207`) with the stated deliberate
servo rest-angle trim offsets (−3°, −2°, −1°, 0°, +1°, +2° and +3° around
the 90° rest angle in `#448`) at nominal arm and bracket geometry (`shaft_y`
37 mm, `spoke_angle` 45°, `pad_radius` 26 mm, `pad_r` 5 mm, felt 2 mm, zero
foam and print offsets, and nominal torque). Neither axis is a measurement.

In the model, a positive shaft-offset delta moves the shaft toward the wall in
the fixed cradle (`effective shaft_y = shaft_y − shaft_off`) equally for both
pads, while a positive rest-angle trim increases the servo rest angle above
90°, adding trim to the upper spoke's angle from the wall-pointing direction
and subtracting trim from the lower spoke's angle (negative trim swaps the
pads; the physical upper/lower direction depends on horn mounting). First
touch is at each pad's out-tilted half, and required swing targets the nominal
1.75 mm press depth from the 11° reference swing, measured from the trimmed
rest position toward the wall.

| Shaft offset input (mm) | Trim input (deg) | Rest angle (deg) | Upper flat rest (mm) | Upper tilted rest (mm) | Upper first touch (deg) | Upper required swing (deg) | Lower flat rest (mm) | Lower tilted rest (mm) | Lower first touch (deg) | Lower required swing (deg) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| −1 | −3 | 87.00 | 2.68 | 1.48 | 5.13 | 12.17 | 4.60 | 3.40 | 11.13 | 18.17 |
| −1 | −2 | 88.00 | 2.98 | 1.78 | 6.13 | 13.17 | 4.27 | 3.07 | 10.13 | 17.17 |
| −1 | −1 | 89.00 | 3.30 | 2.10 | 7.13 | 14.17 | 3.94 | 2.74 | 9.13 | 16.17 |
| −1 | 0 | 90.00 | 3.62 | 2.42 | 8.13 | 15.17 | 3.62 | 2.42 | 8.13 | 15.17 |
| −1 | +1 | 91.00 | 3.94 | 2.74 | 9.13 | 16.17 | 3.30 | 2.10 | 7.13 | 14.17 |
| −1 | +2 | 92.00 | 4.27 | 3.07 | 10.13 | 17.17 | 2.98 | 1.78 | 6.13 | 13.17 |
| −1 | +3 | 93.00 | 4.60 | 3.40 | 11.13 | 18.17 | 2.68 | 1.48 | 5.13 | 12.17 |
| 0 | −3 | 87.00 | 1.68 | 0.48 | 1.60 | 8.00 | 3.60 | 2.40 | 7.60 | 14.00 |
| 0 | −2 | 88.00 | 1.98 | 0.78 | 2.60 | 9.00 | 3.27 | 2.07 | 6.60 | 13.00 |
| 0 | −1 | 89.00 | 2.30 | 1.10 | 3.60 | 10.00 | 2.94 | 1.74 | 5.60 | 12.00 |
| 0 | 0 | 90.00 | 2.62 | 1.42 | 4.60 | 11.00 | 2.62 | 1.42 | 4.60 | 11.00 |
| 0 | +1 | 91.00 | 2.94 | 1.74 | 5.60 | 12.00 | 2.30 | 1.10 | 3.60 | 10.00 |
| 0 | +2 | 92.00 | 3.27 | 2.07 | 6.60 | 13.00 | 1.98 | 0.78 | 2.60 | 9.00 |
| 0 | +3 | 93.00 | 3.60 | 2.40 | 7.60 | 14.00 | 1.68 | 0.48 | 1.60 | 8.00 |
| +1 | −3 | 87.00 | 0.68 | −0.52 | −1.69 | 4.24 | 2.60 | 1.40 | 4.31 | 10.24 |
| +1 | −2 | 88.00 | 0.98 | −0.22 | −0.69 | 5.24 | 2.27 | 1.07 | 3.31 | 9.24 |
| +1 | −1 | 89.00 | 1.30 | 0.10 | 0.31 | 6.24 | 1.94 | 0.74 | 2.31 | 8.24 |
| +1 | 0 | 90.00 | 1.62 | 0.42 | 1.31 | 7.24 | 1.62 | 0.42 | 1.31 | 7.24 |
| +1 | +1 | 91.00 | 1.94 | 0.74 | 2.31 | 8.24 | 1.30 | 0.10 | 0.31 | 6.24 |
| +1 | +2 | 92.00 | 2.27 | 1.07 | 3.31 | 9.24 | 0.98 | −0.22 | −0.69 | 5.24 |
| +1 | +3 | 93.00 | 2.60 | 1.40 | 4.31 | 10.24 | 0.68 | −0.52 | −1.69 | 4.24 |

For each stated shaft offset (the offset grid corners −1 mm and +1 mm and the
0 mm centre), the rest-angle trim needed to bring the upper pad's required
swing back to the nominal 11.00° (`11.00° − untrimmed required swing`, with
negating the trim bringing the lower pad to 11.00° and swapping upper and
lower) is:

| Shaft offset input (mm) | Untrimmed swing (deg) | Trim needed (deg) | Rest angle (deg) | Upper flat rest (mm) | Upper tilted rest (mm) | Upper first touch (deg) | Upper required swing (deg) | Lower flat rest (mm) | Lower tilted rest (mm) | Lower first touch (deg) | Lower required swing (deg) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| −1 | 15.17 | −4.17 | 85.83 | 2.33 | 1.13 | 3.96 | 11.00 | 5.00 | 3.80 | 12.30 | 19.34 |
| 0 | 11.00 | 0.00 | 90.00 | 2.62 | 1.42 | 4.60 | 11.00 | 2.62 | 1.42 | 4.60 | 11.00 |
| +1 | 7.24 | 3.76 | 93.76 | 2.86 | 1.66 | 5.07 | 11.00 | 0.45 | −0.75 | −2.45 | 3.48 |

The `0 mm` shaft-offset edge matches `#448` (`--rest-trim-sweep`), and the
`0°` trim edge matches the `#207` `--sweep` shaft-offset slice (`−1, 0, +1 mm`
at zero foam and print tolerance, nominal torque) on both pads. At the
`(0 mm, 0°)` centre, zero trim (`0.00°`, `90.00°` rest angle) is needed and
both pads match the existing nominal figures (`2.62 mm` flat rest clearance,
`1.42 mm` out-tilted rest clearance, `4.60°` first touch and `11.00°` required
swing). At the `±1 mm` shaft-offset corners, restoring one pad to `11.00°`
requires `−4.17°` (`85.83°` rest angle) at `−1 mm` and `+3.76°` (`93.76°` rest
angle) at `+1 mm` — matching the single-pad magnitudes in `#216` Option 3 and
exceeding the default `±3°` `#448` trim band (`(−1 mm, −3°)` reaches `12.17°`
and `(+1 mm, +3°)` reaches `10.24°` on the upper pad). Because shaft offset
shifts both pads in the same direction relative to the wall while deliberate
servo rest-angle trim rotates the two rigid spokes in opposite directions,
no single rest-angle trim restores both pads to `11.00°` simultaneously at any
nonzero shaft offset: bringing the upper pad to `11.00°` shifts the lower pad
to `19.34°` at `−1 mm` and to `3.48°` (with `−0.75 mm` out-tilted rest
clearance and `−2.45°` first touch) at `+1 mm`. Use `--shaft-offsets MM,...`,
`--rest-trims DEG,...` (keeping both spokes on the modelled 0–180° cosine
branch), and `--swing DEG` (past nominal first touch up to the nominal spoke
angle) to evaluate other analysis inputs.

## Horn spline seating and shaft offset (Issue #266)

**Analysis input.** The 9 g servo class is modeled with an assumed 25-tooth
horn spline, which gives a fixed seating error of ±14.4° for one tooth
(`360° / 25`). As in #247, a positive seating error adds to the upper spoke's
rest angle and subtracts from the lower spoke's rest angle. A positive shaft
offset delta moves the shaft toward the wall in the fixed cradle. Foam,
print tolerance and torque stay nominal.

```sh
python3 tools/arm_sensitivity.py --spline-offset-sweep
```

The default shaft-offset axis is −1, 0 and +1 mm relative to the CAD offset
of 5.2 mm. Both pads use the nominal 1.75 mm press depth into the out-tilted
half, derived at an 11° swing. Use `--shaft-offsets` to sample other shaft
offsets and `--swing` to change the nominal depth target.

| Shaft offset delta (mm) | Horn seating (teeth) | Upper flat (mm) | Upper tilted (mm) | Upper swing (deg) | Lower flat (mm) | Lower tilted (mm) | Lower swing (deg) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| −1 | −1 | −0.38 | −1.58 | 0.77 | 8.76 | 7.56 | 29.57 |
| −1 | +1 | 8.76 | 7.56 | 29.57 | −0.38 | −1.58 | 0.77 |
| 0 | −1 | −1.38 | −2.58 | −3.40 | 7.76 | 6.56 | 25.40 |
| 0 | +1 | 7.76 | 6.56 | 25.40 | −1.38 | −2.58 | −3.40 |
| +1 | −1 | −2.38 | −3.58 | −7.16 | 6.76 | 5.56 | 21.64 |
| +1 | +1 | 6.76 | 5.56 | 21.64 | −2.38 | −3.58 | −7.16 |

At every default shaft offset, the pad rotated toward the wall has negative
rest clearance to both modeled faces. At 0 and +1 mm shaft-offset delta,
that pad is already past the press target at rest, shown as negative swing.
The other pad requires 21.64–29.57° across the same three shaft offsets.

## Horn spline tooth count (Issue #456)

```sh
python3 tools/arm_sensitivity.py --spline-teeth-sweep
```

The 20-, 25- and 30-tooth horn splines are stated analysis inputs bracketing
the [`#266` 25-tooth 9 g servo-class assumption](#horn-spline-seating-and-shaft-offset-issue-266),
not measurements. This sweep evaluates a one-tooth seating error in either
direction at nominal arm and bracket geometry (`shaft_y` 37 mm, `spoke_angle`
45°, `pad_radius` 26 mm, `pad_r` 5 mm, felt 2 mm, zero shaft, foam and print
offsets, and nominal torque).

Each tooth count sets the angular step per tooth to `360° / teeth` (18.00° at
20 teeth, 14.40° at 25 teeth and 12.00° at 30 teeth). As in `#266`, a `+1`
tooth seating offset adds one step to the upper spoke's angle from the
wall-pointing direction and subtracts one step from the lower spoke's angle,
rotating the upper pad away from the wall and the lower pad toward it; `−1`
tooth swaps the two pads (the physical upper/lower direction depends on horn
mounting). First touch is at each pad's out-tilted half, and required swing
targets the nominal 1.75 mm press depth from the 11° reference swing,
measured from the seated rest position toward the wall.

| Teeth input | Step (deg) | Horn seating (teeth) | Upper flat rest (mm) | Upper tilted rest (mm) | Upper first touch (deg) | Upper required swing (deg) | Lower flat rest (mm) | Lower tilted rest (mm) | Lower first touch (deg) | Lower required swing (deg) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 20 | 18.00 | −1 | −2.17 | −3.37 | −13.40 | −7.00 | 9.20 | 8.00 | 22.60 | 29.00 |
| 20 | 18.00 | +1 | 9.20 | 8.00 | 22.60 | 29.00 | −2.17 | −3.37 | −13.40 | −7.00 |
| 25 | 14.40 | −1 | −1.38 | −2.58 | −9.80 | −3.40 | 7.76 | 6.56 | 19.00 | 25.40 |
| 25 | 14.40 | +1 | 7.76 | 6.56 | 19.00 | 25.40 | −1.38 | −2.58 | −9.80 | −3.40 |
| 30 | 12.00 | −1 | −0.81 | −2.01 | −7.40 | −1.00 | 6.84 | 5.64 | 16.60 | 23.00 |
| 30 | 12.00 | +1 | 6.84 | 5.64 | 16.60 | 23.00 | −0.81 | −2.01 | −7.40 | −1.00 |

At 25 teeth (14.40° per tooth), both `−1` and `+1` tooth rows match the
existing `#266` `--spline-offset-sweep` rest clearances and required swings
at zero shaft offset (`−1.38 mm` flat, `−2.58 mm` out-tilted and `−3.40°`
required swing on the closer pad; `7.76 mm` flat, `6.56 mm` out-tilted and
`25.40°` required swing on the farther pad), with first touch at `−9.80°` and
`19.00°`. Across 20–30 teeth, the pad rotated toward the wall keeps negative
rest clearance to both faces (`−2.17` to `−0.81 mm` flat, `−3.37` to
`−2.01 mm` out-tilted), negative first touch (`−13.40°` to `−7.40°`), and
negative required swing (`−7.00°` to `−1.00°`, already past the 1.75 mm press
target at rest). The pad rotated away from the wall spans `6.84–9.20 mm` flat
rest clearance, `5.64–8.00 mm` out-tilted rest clearance, `16.60°–22.60°`
first touch and `23.00°–29.00°` required swing — remaining above the existing
11–15° tuning window throughout the sweep. Use `--spline-teeth COUNT,...` to
supply other positive integer tooth counts (keeping both spokes on the
modelled 0–180° cosine branch, i.e. at least 8 teeth at nominal `spoke_angle`
45°) and `--swing DEG` to change the nominal press-depth target (past nominal
first touch up to the nominal spoke angle).

## Adhesive pad tilt and seating offset (Issue #254)

```sh
python3 tools/arm_sensitivity.py --pad-tilt-sweep
```

The model tilts the wall bracket's adhesive pad across its 80 mm CAD height.
At height `z` from the pad midpoint, tilt `θ` adds an equivalent wall-normal
seating offset of `z * tan(θ)` to the existing shaft displacement `dx`.
Positive displacement moves the shaft away from the wall. The analysis holds
the arm angles fixed and applies the local offset as a Y translation. With
full #216 seating cancellation, `s = -dx` removes the displacement at the
midpoint and the tilt term remains. At 1° the tilt term spans −0.70 to +0.70 mm.

Each edge uses all 81 original grid rows at zero rest-angle offset and the
same 1.75 mm nominal target depth. For this target, both edges are reachable
throughout the grid and bound the required swing across the pad because swing
increases with displacement. At 0° the edges have the same offset, so the
tool evaluates the grid once per cancellation case. A different `--swing DEG`
sets a different nominal target. If an edge cannot reach that target, the
tool counts it as unreachable and reports the range among the reachable samples.

| Pad tilt (deg) | Required swing without cancellation (deg) | Required swing with cancellation (deg) |
|---:|---:|---:|
| 0 | 5.47–22.70 | 11.00–11.00 |
| 0.25 | 4.87–23.73 | 10.32–11.69 |
| 0.50 | 4.28–24.82 | 9.65–12.40 |
| 0.75 | 3.69–25.97 | 8.99–13.12 |
| 1 | 3.12–27.18 | 8.34–13.86 |

## Seating-cancellation fraction sweep (Issue #400)

```sh
python3 tools/arm_sensitivity.py --seating-fraction-sweep
```

The 0%, 25%, 50%, 75% and 100% cancellation fractions are stated analysis
inputs, not measurements. Each fraction evaluates the same 81-row `#207` grid
(shaft-offset delta `{-1, 0, +1} mm`, foam tape `{0, 0.5, 1} mm`, print
Y-tolerance `{-0.5, 0, +0.5} mm`, torque scale `{0.8, 1, 1.2}`) with zero
rest-angle offset and the nominal 1.75 mm press depth target from the 11°
reference swing. In each row, per-unit seating adjustment removes fraction `f`
of the starting shaft displacement `dx = -shaft_off + foam + print`, leaving
residual displacement `(1 - f) * dx`.

| Cancellation input (%) | Required swing range (deg) | In 11–15 deg window |
|---:|---:|---:|
| 0 | 5.47–22.70 | 27/81 (33.33%) |
| 25 | 6.79–19.31 | 39/81 (48.15%) |
| 50 | 8.15–16.30 | 51/81 (62.96%) |
| 75 | 9.55–13.55 | 60/81 (74.07%) |
| 100 | 11.00–11.00 | 81/81 (100.00%) |

0% matches the unmitigated `#207` baseline grid and 100% matches `#216` full
seating cancellation. At 75% cancellation, all 60 rows with non-negative
starting displacement lie inside the existing 11–15° tuning window while the
21 negative-displacement rows sit between 9.55° and 10.51°. In-window counts
use unrounded required swings. Use `--seating-fractions FRACTION,...` to
supply other analysis inputs from 0 to 1 (for example, `0,0.5,1`) and
`--swing DEG` to change the nominal press-depth target up to the nominal
spoke angle.

## Wall plate protrusion (Issue #280)

```sh
python3 tools/arm_sensitivity.py --plate-protrusion-sweep
```

The default samples span ±1 mm from the U0-measured plate face, which sits
about 6 mm proud of the wall. The model assumes both rocker faces follow
the plate by the same amount, with the bracket mounted beside it on the wall.
In the nominal rocker frame, a +1 mm protrusion shifts the entire servo
assembly 1 mm toward the rocker. This reduces the modeled `shaft_y` by 1 mm
and gives the same pad-to-rocker geometry as a +1 mm shaft-offset delta in
the fixed cradle. The servo's shaft-to-body offset stays nominal in this study.

All other inputs are nominal. First touch is with the out-tilted half.
Required swing reaches the nominal 1.75 mm press depth from the 11° reference
swing. Use `--plate-offsets=-1,-0.5,0,0.5,1` to sample other offsets and
`--swing DEG` to set a different nominal target depth.

| Plate offset from U0 (mm) | Flat rest clearance (mm) | Out-tilted rest clearance (mm) | First touch (deg) | Required swing (deg) |
|---:|---:|---:|---:|---:|
| −1 | 3.62 | 2.42 | 8.13 | 15.17 |
| 0 | 2.62 | 1.42 | 4.60 | 11.00 |
| +1 | 1.62 | 0.42 | 1.31 | 7.24 |

Across the sampled range, greater protrusion reduces both rest clearances
and both swings. The offsets are illustrative analysis inputs.

## Adhesive bracket creep (Issue #346)

```sh
python3 tools/arm_sensitivity.py --bracket-creep-sweep
```

Elapsed months and outward assembly drift are hypothetical analysis inputs.
At each listed month, the tool evaluates the same set of drift scenarios
independently. The model keeps the rocker fixed and adds outward drift to
`shaft_y`. This reverses the whole-assembly shift from plate protrusion, so a
1 mm outward drift gives the geometry of a −1 mm plate offset.

At the nominal 11° reference, full press targets the zero-drift depth of
1.75 mm into the out-tilted half. A margin is the reference swing minus the
swing needed for first touch or full press. Changes are relative to zero
drift, where the first-touch margin is 6.40° and the full-press margin is 0°.

| Elapsed month input | Drift input (mm) | Required swing (deg) | Swing growth (deg) | First-touch margin change (deg) | Full-press margin change (deg) |
|---:|---:|---:|---:|---:|---:|
| 6 and 12 | 0 | 11.00 | 0.00 | 0.00 | 0.00 |
| 6 and 12 | 0.5 | 13.02 | 2.02 | −1.73 | −2.02 |
| 6 and 12 | 1.0 | 15.17 | 4.17 | −3.53 | −4.17 |

Use `--creep-months MONTHS,...` and `--creep-drifts MM,...` to supply other
nonnegative inputs. Use `--swing DEG` to change the reference swing and its
zero-drift target depth. The reference swing must reach past first touch and
can go up to the nominal spoke angle.

## Vertical centre offset (Issue #378)

```sh
python3 tools/arm_sensitivity.py --vertical-offset-sweep
```

The −3, −1.5, 0, +1.5 and +3 mm vertical offsets are illustrative analysis
inputs, not measurements. Positive offsets place the servo centre above
rocker-centre height and negative offsets place it below, with all other
arm and bracket inputs held nominal. Using the existing nominal 1.2 mm rise
at the 18.38 mm rest pad height to estimate the local rocker-face slope,
the flat face stays fixed while a positive servo offset shifts the out-tilted
face away from the wall for the upper pad and toward the wall for the lower
pad (equivalent to an equal and opposite rocker pivot offset). First touch
is at each pad's out-tilted face, and required swing targets the nominal
1.75 mm press depth from the 11° reference swing.

| Vertical offset input (mm) | Upper flat rest (mm) | Upper tilted rest (mm) | Upper first touch (deg) | Upper required swing (deg) | Lower flat rest (mm) | Lower tilted rest (mm) | Lower first touch (deg) | Lower required swing (deg) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| −3 | 2.62 | 1.61 | 5.27 | 11.78 | 2.62 | 1.22 | 3.94 | 10.24 |
| −1.5 | 2.62 | 1.51 | 4.93 | 11.39 | 2.62 | 1.32 | 4.27 | 10.62 |
| 0 | 2.62 | 1.42 | 4.60 | 11.00 | 2.62 | 1.42 | 4.60 | 11.00 |
| +1.5 | 2.62 | 1.32 | 4.27 | 10.62 | 2.62 | 1.51 | 4.93 | 11.39 |
| +3 | 2.62 | 1.22 | 3.94 | 10.24 | 2.62 | 1.61 | 5.27 | 11.78 |

Use `--vertical-offsets MM,...` to supply other analysis inputs and
`--swing DEG` to change the nominal target press depth. The reference swing
must reach past nominal first touch and can go up to the nominal spoke angle.

## Combined plate dome and vertical centre offset (Issue #408)

```sh
python3 tools/arm_sensitivity.py --dome-vertical-sweep
```

This combined sweep pairs the stated plate dome height analysis inputs
(0, 0.5, 1.0 and 1.5 mm from `#338`) with the stated vertical centre offset
analysis inputs (−3, −1.5, 0, +1.5 and +3 mm from `#378`) at nominal arm
and bracket geometry. Neither axis is a measurement. Dome height adds an
equal outward rise to both pads' flat and out-tilted faces while holding the
bracket and arm fixed, leaving the nominal 1.2 mm rocker tilt rise at the
18.38 mm rest pad height unchanged. Vertical offset keeps the flat face
fixed and adds the local-slope shift away from the wall on the upper
out-tilted face and toward the wall on the lower out-tilted face for positive
offsets (and the reverse for negative offsets). First touch is at each pad's
out-tilted face, and required swing targets the nominal 1.75 mm press depth
from the 11° reference swing.

| Dome height input (mm) | Vertical offset input (mm) | Upper flat rest (mm) | Upper tilted rest (mm) | Upper first touch (deg) | Upper required swing (deg) | Lower flat rest (mm) | Lower tilted rest (mm) | Lower first touch (deg) | Lower required swing (deg) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | −3 | 2.62 | 1.61 | 5.27 | 11.78 | 2.62 | 1.22 | 3.94 | 10.24 |
| 0 | −1.5 | 2.62 | 1.51 | 4.93 | 11.39 | 2.62 | 1.32 | 4.27 | 10.62 |
| 0 | 0 | 2.62 | 1.42 | 4.60 | 11.00 | 2.62 | 1.42 | 4.60 | 11.00 |
| 0 | +1.5 | 2.62 | 1.32 | 4.27 | 10.62 | 2.62 | 1.51 | 4.93 | 11.39 |
| 0 | +3 | 2.62 | 1.22 | 3.94 | 10.24 | 2.62 | 1.61 | 5.27 | 11.78 |
| 0.5 | −3 | 2.12 | 1.11 | 3.58 | 9.82 | 2.12 | 0.72 | 2.29 | 8.35 |
| 0.5 | −1.5 | 2.12 | 1.01 | 3.25 | 9.45 | 2.12 | 0.82 | 2.61 | 8.71 |
| 0.5 | 0 | 2.12 | 0.92 | 2.93 | 9.08 | 2.12 | 0.92 | 2.93 | 9.08 |
| 0.5 | +1.5 | 2.12 | 0.82 | 2.61 | 8.71 | 2.12 | 1.01 | 3.25 | 9.45 |
| 0.5 | +3 | 2.12 | 0.72 | 2.29 | 8.35 | 2.12 | 1.11 | 3.58 | 9.82 |
| 1 | −3 | 1.62 | 0.61 | 1.94 | 7.95 | 1.62 | 0.22 | 0.69 | 6.54 |
| 1 | −1.5 | 1.62 | 0.51 | 1.62 | 7.59 | 1.62 | 0.32 | 1.00 | 6.89 |
| 1 | 0 | 1.62 | 0.42 | 1.31 | 7.24 | 1.62 | 0.42 | 1.31 | 7.24 |
| 1 | +1.5 | 1.62 | 0.32 | 1.00 | 6.89 | 1.62 | 0.51 | 1.62 | 7.59 |
| 1 | +3 | 1.62 | 0.22 | 0.69 | 6.54 | 1.62 | 0.61 | 1.94 | 7.95 |
| 1.5 | −3 | 1.12 | 0.11 | 0.35 | 6.16 | 1.12 | −0.28 | −0.87 | 4.80 |
| 1.5 | −1.5 | 1.12 | 0.01 | 0.04 | 5.82 | 1.12 | −0.18 | −0.57 | 5.14 |
| 1.5 | 0 | 1.12 | −0.08 | −0.26 | 5.47 | 1.12 | −0.08 | −0.26 | 5.47 |
| 1.5 | +1.5 | 1.12 | −0.18 | −0.57 | 5.14 | 1.12 | 0.01 | 0.04 | 5.82 |
| 1.5 | +3 | 1.12 | −0.28 | −0.87 | 4.80 | 1.12 | 0.11 | 0.35 | 6.16 |

The zero-dome edge matches `#378` (`--vertical-offset-sweep`), and the
zero-vertical-offset edge matches `#338` (`--plate-dome-sweep`) rest
clearances and first-touch swings. Across the 20 combinations, flat rest
clearance spans 1.12–2.62 mm, out-tilted rest clearance spans −0.28 to
+1.61 mm, first-touch swing spans −0.87° to 5.27°, and required swing spans
4.80°–11.78°. Opposite vertical offsets at the same dome height swap the
upper and lower pad results. At 1.5 mm dome height, a nonzero vertical offset
reinforces the negative out-tilted rest clearance on one pad (down to
−0.28 mm and −0.87° first touch at ±3 mm) while partially offsetting it on
the opposite pad (back to +0.01 mm at ±1.5 mm and +0.11 mm at ±3 mm). Use
`--dome-heights MM,...` (nonnegative), `--vertical-offsets MM,...`, and
`--swing DEG` (past nominal first touch up to the nominal spoke angle) to
evaluate other analysis inputs.

## Effective arm radius (Issue #285)

```sh
python3 tools/arm_sensitivity.py --arm-radius-sweep
```

The sweep varies `pad_radius`, the distance R from the shaft axis to the pad
centre, by ±2 mm around the CAD nominal of 26 mm. Shaft position, rest angle,
pad disc radius and felt thickness stay at their nominal values. First touch
is with the out-tilted half. The common target is the 1.75 mm press depth
that the nominal radius reaches at the 11° reference swing.

The wall-directed projection is the Y component of the tangential force
at the pad centre, `(T/R) × sin(phi)`. All rows use the same 11° reference
swing and nominal torque of 1.8 kg cm. Use `--swing DEG` to change the common
force reference and the nominal press-depth target together.

| R (mm) | Flat rest clearance (mm) | Out-tilted rest clearance (mm) | First touch (deg) | Required swing (deg) | Wall-directed projection (N) |
|---:|---:|---:|---:|---:|---:|
| 24 | 4.03 | 2.83 | 10.59 | 18.91 | 4.11 |
| 25 | 3.32 | 2.12 | 7.37 | 14.56 | 3.95 |
| 26 | 2.62 | 1.42 | 4.60 | 11.00 | 3.80 |
| 27 | 1.91 | 0.71 | 2.17 | 7.97 | 3.66 |
| 28 | 1.20 | 0.00 | 0.00 | 5.34 | 3.53 |

Across these samples, a longer arm reaches the target with less swing and has
a smaller wall-directed force projection at the reference swing. At 28 mm,
the out-tilted rest clearance and first-touch swing both round to zero.

## Asymmetric pad radius (Issue #370)

```sh
python3 tools/arm_sensitivity.py --asymmetric-pad-radius-sweep
```

The −2, −1, 0, +1 and +2 mm radius differences are illustrative analysis
inputs, not measurements. Each stated difference is added to the upper pad's
`pad_radius` around the 26 mm CAD nominal while the lower pad stays at 26 mm
(applying the difference to the lower pad swaps the upper and lower results).
Shaft position, rest angle, pad disc radius and felt thickness stay at their
nominal values. First touch is at each pad's out-tilted half, and required
swing targets the nominal 1.75 mm press depth from the 11° reference swing.

| Radius diff input (mm) | Upper flat rest (mm) | Upper tilted rest (mm) | Upper first touch (deg) | Upper required swing (deg) | Lower flat rest (mm) | Lower tilted rest (mm) | Lower first touch (deg) | Lower required swing (deg) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| −2 | 4.03 | 2.83 | 10.59 | 18.91 | 2.62 | 1.42 | 4.60 | 11.00 |
| −1 | 3.32 | 2.12 | 7.37 | 14.56 | 2.62 | 1.42 | 4.60 | 11.00 |
| 0 | 2.62 | 1.42 | 4.60 | 11.00 | 2.62 | 1.42 | 4.60 | 11.00 |
| +1 | 1.91 | 0.71 | 2.17 | 7.97 | 2.62 | 1.42 | 4.60 | 11.00 |
| +2 | 1.20 | 0.00 | 0.00 | 5.34 | 2.62 | 1.42 | 4.60 | 11.00 |

Use `--radius-diffs MM,...` to supply other analysis inputs (each resulting
`pad_radius` must stay positive) and `--swing DEG` to change the nominal
target press depth up to the nominal spoke angle.

## Horn length tolerance (Issue #416)

```sh
python3 tools/arm_sensitivity.py --horn-tolerance-sweep
```

The −0.5, −0.25, 0, +0.25 and +0.5 mm horn hole position tolerances are
stated analysis inputs around the 26 mm CAD nominal `pad_radius`, not
measurements. This axis models horn length or hole-position tolerance on the
nominal R = 26 mm arm, distinct from the `#285` arm-radius redesign axis
(24–28 mm in 1 mm steps). Each tolerance shifts effective `pad_radius` R for
both spokes while `shaft_y` (37 mm), `spoke_angle` (45°), `pad_r` (5 mm) and
felt thickness (2 mm) stay at their nominal values.

First touch is at the out-tilted half, and required swing targets the nominal
1.75 mm press depth reached at the 11° reference swing. The wall-directed
projection is `(T / R) × sin(phi)` at each row's required swing with nominal
1.8 kg cm servo torque, not the contact normal force.

| Horn tolerance input (mm) | Effective R (mm) | Flat rest (mm) | Tilted rest (mm) | First touch (deg) | Required swing (deg) | Wall-directed projection (N) |
|---:|---:|---:|---:|---:|---:|---:|
| −0.5 | 25.50 | 2.97 | 1.77 | 5.94 | 12.70 | 3.70 |
| −0.25 | 25.75 | 2.79 | 1.59 | 5.26 | 11.83 | 3.75 |
| 0 | 26.00 | 2.62 | 1.42 | 4.60 | 11.00 | 3.80 |
| +0.25 | 26.25 | 2.44 | 1.24 | 3.96 | 10.20 | 3.84 |
| +0.5 | 26.50 | 2.26 | 1.06 | 3.35 | 9.43 | 3.87 |

At zero tolerance, all figures match the nominal point (2.62 mm flat rest
clearance, 1.42 mm out-tilted rest clearance, 4.60° first touch, 11.00°
required swing and 3.80 N wall-directed projection). Across the ±0.5 mm band,
required swing spans 9.43°–12.70° (a 3.27° range) and wall-directed force
projection at the required swing spans 3.70–3.87 N: a shorter horn requires a
larger swing to reach 1.75 mm of press depth, reducing `phi` and `sin(phi)`
faster than `T / R` rises, whereas `#285` evaluates the force projection at
the fixed 11° reference swing. The legacy 5.5 N figure in
[`LIGHT_SWITCH.md`](LIGHT_SWITCH.md) remains unreconciled and the 2–4 N
rocker force estimate remains unverified. Use `--horn-tolerances MM,...` to
supply other analysis inputs (each resulting effective radius must stay
positive) and `--swing DEG` to change the nominal press-depth target (past
first touch up to the nominal spoke angle).

## Rocker stiffness (Issue #293)

```sh
python3 tools/arm_sensitivity.py --rocker-stiffness-sweep
```

At nominal geometry, the 11° reference swing reaches 1.75 mm into the
out-tilted rocker half. The stiffness scale multiplies that depth as a
proxy for a softer or stiffer rocker. The pad reaches the same first-touch
angle in every row because the scale applies to travel after contact.
Use `--rocker-stiffness-scales SCALE,...` to supply other positive multipliers
and `--swing DEG` to set the reference depth. The reference swing must reach
past first touch and can go up to the nominal spoke angle.

| Stiffness scale | Target depth (mm) | First touch (deg) | Required swing (deg) | Wall-directed projection (N) |
|---:|---:|---:|---:|---:|
| 0.75 | 1.32 | 4.60 | 9.31 | 3.96 |
| 1.0 | 1.75 | 4.60 | 11.00 | 3.80 |
| 1.5 | 2.63 | 4.60 | 14.63 | 3.43 |
| 2.0 | 3.51 | 4.60 | 18.71 | 3.01 |

The 1.5× case requires 14.63° of swing, 0.37° below the top of the existing
11–15° tuning range. The 2× case requires 18.71°. The projection is the
wall-directed component of the tangential pad force at each required swing
with nominal servo torque. These travel scales are illustrative. The
2–4 N rocker force estimate remains unverified.

## Required press travel scale (Issue #393)

```sh
python3 tools/arm_sensitivity.py --travel-scale-sweep
```

The 0.8, 1.0, 1.2 and 1.5 travel scale multipliers are illustrative analysis
inputs, not measurements. At the nominal configuration (`shaft_y` 37 mm,
`spoke_angle` 45°, `pad_radius` 26 mm, `pad_r` 5 mm, felt 2 mm), the 11°
reference swing reaches 1.75 mm of press travel into the out-tilted rocker
half. Each multiplier scales that required press travel after contact while
all other inputs stay nominal, so first touch remains 4.60° in every row.

| Travel scale input (×) | Target travel (mm) | First touch (deg) | Required swing (deg) | Wall-directed projection (N) |
|---:|---:|---:|---:|---:|
| 0.8 | 1.40 | 4.60 | 9.64 | 3.93 |
| 1.0 | 1.75 | 4.60 | 11.00 | 3.80 |
| 1.2 | 2.11 | 4.60 | 12.41 | 3.66 |
| 1.5 | 2.63 | 4.60 | 14.63 | 3.43 |

Across these analysis inputs, required swing runs from 9.64° at 0.8× to
14.63° at 1.5× (0.37° below the top of the existing 11–15° tuning window).
The wall-directed projection is `(T / R) × sin(phi)` at each required swing
with nominal 1.8 kg cm servo torque, not the contact normal force; deeper
required travel reduces `phi` and lowers the projection from 3.93 N at 0.8×
to 3.43 N at 1.5×. The legacy 5.5 N figure in [`LIGHT_SWITCH.md`](LIGHT_SWITCH.md)
remains unreconciled and the 2–4 N rocker force estimate remains unverified.
Use `--travel-scales SCALE,...` to supply other positive multipliers and
`--swing DEG` to set the reference travel; the reference swing must reach
past first touch and can go up to the nominal spoke angle.

## Servo torque scale (Issue #300)

```sh
python3 tools/arm_sensitivity.py --torque-scale-sweep
```

At nominal geometry (`spoke_angle` 45°, `pad_radius` 26 mm) and the 11°
reference swing (`phi` = 34°), each torque scale multiplies the nominal
1.8 kg cm (177 N mm) servo torque while geometry and swing stay fixed.
Tangential force is `T / R` along the arc at the pad centre, and wall-directed
projection is `(T / R) × sin(phi)`, not the contact normal force. Use
`--torque-scales SCALE,...` to supply other positive multipliers and
`--swing DEG` to evaluate another swing up to the nominal spoke angle.

| Torque scale | Torque (kg cm) | Tangential force (N) | Wall-directed projection (N) |
|---:|---:|---:|---:|
| 0.7 | 1.26 | 4.75 | 2.66 |
| 0.85 | 1.53 | 5.77 | 3.23 |
| 1.0 | 1.80 | 6.79 | 3.80 |
| 1.15 | 2.07 | 7.81 | 4.37 |

Both force quantities scale linearly with torque scale at a fixed swing:
each 15% torque change shifts tangential force by 1.02 N and wall-directed
projection by 0.57 N at 11° swing. At 0.7× nominal torque, the wall-directed
projection is 2.66 N (1.14 N below the 3.80 N nominal projection). These
torque scales are illustrative. The legacy 5.5 N figure in
[`LIGHT_SWITCH.md`](LIGHT_SWITCH.md) remains unreconciled and the 2–4 N
rocker force estimate remains unverified.

## Printed arm flex (Issue #318)

```sh
python3 tools/arm_sensitivity.py --arm-flex-sweep
```

The 0°, 1°, 2° and 3° deflections are illustrative analysis inputs at the
reference press load. At full press, effective swing is commanded swing
minus the stated deflection. The full-press target is the same 1.75 mm
depth reached at the nominal 11° swing with zero flex. Reaching that depth
requires an additional degree of commanded swing per degree of deflection.
First touch uses the unloaded geometry, so its threshold stays fixed.

| Assumed flex (deg) | Effective swing at 11° command (deg) | First touch (deg) | Required swing (deg) | First-touch margin (deg) | Full-press margin (deg) |
|---:|---:|---:|---:|---:|---:|
| 0 | 11.00 | 4.60 | 11.00 | 6.40 | 0.00 |
| 1 | 10.00 | 4.60 | 12.00 | 6.40 | -1.00 |
| 2 | 9.00 | 4.60 | 13.00 | 6.40 | -2.00 |
| 3 | 8.00 | 4.60 | 14.00 | 6.40 | -3.00 |

Each margin is the reference command minus the corresponding threshold.
Use `--flex-deflections DEG,...` to supply other nonnegative analysis inputs
and `--swing DEG` to change both the reference command and its zero-flex
target depth. The reference swing must reach past first touch and can go
up to the nominal spoke angle.

## Servo horn torsional flex (Issue #362)

```sh
python3 tools/arm_sensitivity.py --horn-flex-sweep
```

The 0°, 1°, 2° and 3° horn twist angles are illustrative analysis inputs at
the reference press load, not measurements. Under torsional flex at full
press, the horn loses effective swing equal to the stated twist angle
(effective swing equals commanded swing minus horn twist). The full-press
target is the same 1.75 mm depth reached at the nominal 11° swing with zero
twist, so reaching that depth requires one additional degree of commanded
swing per degree of horn twist. First touch uses the unloaded geometry, so
its threshold and margin stay fixed.

| Horn twist input (deg) | Effective swing at 11° command (deg) | Effective swing loss (deg) | First touch (deg) | Required swing (deg) | First-touch margin (deg) | First-touch margin change (deg) | Full-press margin change (deg) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 11.00 | 0.00 | 4.60 | 11.00 | 6.40 | 0.00 | 0.00 |
| 1 | 10.00 | 1.00 | 4.60 | 12.00 | 6.40 | 0.00 | -1.00 |
| 2 | 9.00 | 2.00 | 4.60 | 13.00 | 6.40 | 0.00 | -2.00 |
| 3 | 8.00 | 3.00 | 4.60 | 14.00 | 6.40 | 0.00 | -3.00 |

Each margin is the reference command minus the corresponding threshold, and
margin changes are relative to zero twist (where the first-touch margin is
6.40° and the full-press margin is 0.00°). Use `--horn-twists DEG,...` to
supply other nonnegative analysis inputs and `--swing DEG` to change both
the reference command and its zero-twist target depth. The reference swing
must reach past first touch and can go up to the nominal spoke angle.

## Servo command lag (Issue #323)

```sh
python3 tools/arm_sensitivity.py --command-lag-sweep
```

The 0%, 10%, 25% and 50% lag fractions are illustrative analysis inputs
for the share of the commanded swing still outstanding when the hold
begins. Effective swing is the command multiplied by one minus that
fraction. The nominal geometry gives first touch at 4.60° of achieved
swing and a full-press depth of 1.75 mm at the 11° zero-lag reference.

| Lag input (%) | Effective swing (deg) | Press depth (mm) | First touch (deg) | First-touch margin (deg) | Full-press margin (deg) |
|---:|---:|---:|---:|---:|---:|
| 0 | 11.00 | 1.75 | 4.60 | 6.40 | 0.00 |
| 10 | 9.90 | 1.47 | 4.60 | 5.30 | -1.10 |
| 25 | 8.25 | 1.03 | 4.60 | 3.65 | -2.75 |
| 50 | 5.50 | 0.26 | 4.60 | 0.90 | -5.50 |

Margins are effective swing minus the corresponding first-touch or
zero-lag reference swing. Negative depth indicates a gap to the
out-tilted face at hold start. Use `--lag-fractions FRACTION,...` to
supply values from 0 to 1 (for example, `0,0.25,1`). Use `--swing DEG`
to change the command and its zero-lag full-press target. The reference
swing must reach past first touch and can go up to the nominal spoke angle.
