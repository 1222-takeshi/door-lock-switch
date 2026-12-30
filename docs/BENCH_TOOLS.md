# Bench tools index (U1–U6)

Run the commands from the repository root. Each Python tool has `--help`.
The index covers bench setup commands and tools that report host findings,
operator confirmations or results from saved files. For bench procedure, pass
and stop criteria, and what to send back, see the [bench quickstart](BENCH_QUICKSTART.md)
and [staged wiring guide](BENCH_WIRING.md). For the end-to-end bench session
flow across these tools, see the [session runbook](SESSION_RUNBOOK.md).

## Preflight and wiring checklists

| Command | Inputs and report | Exit codes |
|---|---|---|
| `python3 tools/preflight.py` | Reports checkout state, bench files, toolchain information from PATH and installed files, and candidate serial device names on Linux or macOS. Overrides are `--root DIR`, `--os linux` or `--os darwin`, and `--dev DIR` (default `/dev`). | `0` no findings, `1` findings, `2` usage error or unsupported OS. |
| `python3 tools/stage_a_checklist.py` | Reuses preflight with the same overrides. Repeat `--confirm` for each of `photo`, `board`, `gpio35-gnd` and `no-servo` as confirmed. `--port NAME` records the operator's explicit port name as text. | `0` all confirmations supplied and no preflight findings, `1` findings or missing confirmations, `2` usage error or unsupported OS. |
| `python3 tools/stage_b_checklist.py` | Each flag records a human confirmation. The flags are `--u2-pass`, `--production-restored`, `--power-off-rewiring`, `--resistors`, `--button`, `--servo-leads`, `--common-ground`, `--external-5v-off` and `--photo-review`. With no flags, it lists the pending items. | `0` all confirmations supplied, `2` pending confirmations or usage error. |

**The [Stage A runner](STAGE_A_RUNNER.md) can overwrite board firmware.**
Run `python3 tools/stage_a_run.py --run-dir NEW` in a terminal with a new
directory outside the checkout. After four typed confirmations, an existing
port name, the checklist and both build checks, it runs the temporary U2
upload, capture and analysis, then the production upload, capture and
analysis. Retype the same port and answer `bench.sh`'s own `UPLOAD` prompt
for each upload. Report physical observations after each usable capture.

After re-inspection, use `--resume DIR` in place of `--run-dir NEW`.
Repeat the confirmations and port. The runner checks the commit and
capture hashes and reruns the analyzers. Heed any pending restore warning.
See the [recovery rules](STAGE_A_RUNNER.md#recovery) for unknown uploads,
the single explicit retry per step and `--restore-only` after a STOP.

Use `--dry-run` for a separate rehearsal with builds and prompts but no
upload or serial monitor. Exit `0` means the requested sequence completed
(serial evidence only for real runs, no evidence for rehearsal), `1`
unfinished or upload outcome unknown, `2` refused, `3` stopped and `130`
interrupted.

The [Stage B runner](STAGE_B_RUNNER.md) implements b0–b11, journal recovery
with `--resume DIR`, and rehearsal with `--dry-run`.
Use `python3 tools/stage_b_run.py --run-dir NEW --u2-log FILE --restore-log FILE`
in a terminal. It checks the saved Stage A logs, collects the typed gates, saves
the checklist and takes the port you type. It retypes the port, then hands the
terminal to `tools/bench.sh flash-main`, which asks for the typed upload word
itself; the runner never answers it. It then takes bounded `serial_capture.py`
captures (boot, taps `t1`–`t4`, a USB power cycle, `t5`), runs the log
analyzers, asks the typed observations and the power gates, and prints a
summary. A tap segment has one attempt: an empty, missing or incomplete tap
capture ends the run unfinished (exit `1`). Exit `0` means serial evidence only.
Exit `3` and every unfinished exit print the shutdown order, and say so while
the servo supply may still be on.

Both checklists print a resume note: confirmations apply to one run only. After any interruption (power loss, USB replug, port change, session restart) re-inspect the bench and pass every flag again; earlier runs' confirmations do not carry over. Valid recorded evidence (for example U2) remains evidence but must be rechecked, not discarded.


Preflight and the checklists open no serial port. Preflight may report
unconfirmed details even with exit `0`. Checklist confirmations are operator
reports. Stage B's exit `0` still carries the wiring guide's instruction to
keep servo power off and wait for explicit instructions before U3.

## Bench setup commands

| Command | Inputs and report | Exit codes |
|---|---|---|
| `tools/bench.sh doctor` | Checks the required sketch files, Arduino CLI, ESP32 core and ESP32Servo library. | `0` checks complete, `1` problems found. |
| `tools/bench.sh u1` | Compiles the production firmware and the light-servo bench sketch without hardware. | `0` both compile, `1` toolchain or build failure. |
| `tools/build_check.sh` | Optional U1 check. Compiles the production sketch with the ESP32 toolchain and builds and runs the battery tests with `g++`. | `0` checks passed, nonzero on failure. |
| `tools/bench.sh ports` | Lists serial ports via `arduino-cli board list`. | Returns the CLI status, or `1` if the CLI is missing. |
| `tools/bench.sh monitor PORT` | Opens the named serial port at 115200 baud. With `BENCH_DRY_RUN=1`, prints the command and leaves the port closed. | Returns the monitor CLI status, `0` for a successful dry run, `1` if a required port or CLI is missing. |
| `python3 tools/serial_capture.py --port PORT --out FILE --seconds N` | Reads the serial port directly (Python standard library, 115200 8N1, after the usual DTR/RTS auto-reset pulse so the board restarts and prints its boot log) for N seconds (above 0, at most 3600) and saves each line as `[YYYY-MM-DD HH:MM:SS.mmm] text` in host local time, the format `bench_log.py` reads; the last partial line is kept. A port that is not a terminal device falls back to `arduino-cli monitor -p PORT -c baudrate=115200` (no shell), which is what the stub tests use; the monitor alone ended at once with no output in the 2026-12-30 Stage A session. The port must be named and exist; the output file must be new and is never overwritten. Uploads nothing and sets no criteria; quit other monitors first. | `0` capture saved for the full time, `1` read or monitor ended early (partial file kept), `2` invalid input, existing output or missing CLI. |
| `tools/bench.sh u2 PORT`, `tools/bench.sh flash-main PORT`, `tools/bench.sh u5 PORT [--cal C] [--ratio R]` or `tools/bench.sh u6 PORT` | Builds and uploads the temporary 60 s timer firmware, production firmware, temporary battery-voltage firmware or auto-cycling light-servo bench sketch, respectively. | `0` upload or dry run completed, `1` for a rejected input, cancelled confirmation, or build or upload failure. |
| `python3 tools/servo_dims.py --length MM --width MM --thickness MM --shaft-offset MM` | Compares caliper measurements with the A1 CAD dimensions and prints a proposed parameter diff. See the [A1 printing guide](../cad/light_switch/PRINTING.md). | `0` all differences within 1 mm, `2` missing or invalid input, `3` dimension warning. Physical fit still needs a bench check. |
| `python3 tools/servo_packet.py record.json` | One saved UTF-8 JSON record with a required boolean `synthetic`, nonblank `commit`, `servo_model`, `caliper` and `photo`, and the four caliper readings `length`, `width`, `thickness` and `shaft_offset` in mm. Runs `servo_dims.py` on the readings and prints the references with its report unchanged. | `0` all differences within 1 mm, `2` invalid input, `3` dimension warning, `4` synthetic example (never reported as a fit). No fit or print approval; physical fit still needs a bench check. |
| `python3 tools/cad_sensitivity.py [--delta MM]` | Read-only. Reads the A1 `wall_bracket.scad` nominals and shows how the gaps between the servo body and the end cheek, tie slots, base edges and base top move when the servo length, width, thickness or shaft offset changes by +/-delta (default 1 mm). A printed cradle feature landing the same distance off has the same effect. Descriptive only: no limit, fit claim or print approval; edits nothing. | `0` printed, `2` invalid `--delta` or unreadable CAD. |
| `python3 tools/arm_sensitivity.py [--delta MM] [--delta-deg DEG] [--swing DEG]` or `python3 tools/arm_sensitivity.py --sweep [--swing DEG] [--shaft-offsets MM,...] [--foam-tapes MM,...] [--print-tols MM,...] [--torque-scales SCALE,...] [--rest-angle-offsets DEG,...]` | Read-only. Derives the two-spoke arm's pad-to-rocker geometry (rest clearance to the flat and out-tilted rocker faces, press depth at a swing, and three separately labelled forces: the tangential force at the pad, its wall-directed and along-face projections, and the frictionless and illustrative-friction contact normal; it also prints that the 5.5 N figure in `docs/LIGHT_SWITCH.md` is not reproduced) from `arm_two_spoke.scad`, `wall_bracket.scad` and the stroke-budget figures in `docs/LIGHT_SWITCH.md`, and shows how each moves when shaft distance, spoke length, pad radius, felt or spoke angle changes. With `--sweep`, prints a descriptive parameter-sweep table over servo shaft-offset delta, foam-tape thickness, print Y-tolerance, servo supply/torque scale and optional rest-angle offset, with the resulting rest angle on the model's 0–180 deg cosine branch. Reports rest clearances, first-touch swing, required swing, whether required swing falls inside the existing 11–15 deg firmware/docs tuning range, and the wall-direction force projection while keeping the 5.5 N discrepancy note. See the [offset mitigation study](OFFSET_MITIGATION.md) for descriptive mounting-choice ranges from this sweep. Descriptive only: no limit, fit claim or print approval; edits nothing. | `0` printed, `2` invalid option or unreadable CAD. |
| `python3 tools/cad_manifest_check.py [--root DIR]` | Read-only. Compares the print set A table in the [A1 printing guide](../cad/light_switch/PRINTING.md) with `tools/cad_expected.json`, `tools/check_cad.sh`, the SCAD sources and the CAD README layer height. Edits nothing and renders nothing. It is a consistency check, not a print approval. | `0` consistent, `1` mismatch, `2` setup error. |

Run `python3 tools/arm_sensitivity.py --seating-error-sweep [--swing DEG]` to
report both pads' flat and out-tilted rest clearances and required swing for
seating errors from −3° to +3° in 1° steps at nominal geometry. A positive error
moves the upper pad away from the wall and the lower pad toward it. See the
[rest-angle seating error study](OFFSET_MITIGATION.md#rest-angle-seating-error-issue-247).

Run `python3 tools/arm_sensitivity.py --rest-trim-sweep [--swing DEG] [--rest-trims DEG,...]`
to sweep stated deliberate servo rest-angle trim offsets around the 90° rest
angle (default −3° to +3° in 1° steps, i.e. 87°–93°, as analysis inputs,
distinct from the `#247` rest-angle seating error axis) and report the trimmed
rest angle, flat and out-tilted rest clearances, first touch and required
swing for both pads at nominal geometry. See the
[servo rest-angle trim study](OFFSET_MITIGATION.md#servo-rest-angle-trim-issue-448).

Run `python3 tools/arm_sensitivity.py --trim-offset-sweep [--swing DEG] [--shaft-offsets MM,...] [--rest-trims DEG,...]`
to sweep stated shaft-offset deltas (default −1, 0 and +1 mm from `#207`) and
stated deliberate servo rest-angle trim offsets around 90° (default −3° to +3°
in 1° steps from `#448`) together at nominal geometry, reporting flat and
out-tilted rest clearances, first touch and required swing for both pads across
the combined grid and the rest-angle trim needed at each stated shaft offset
(offset grid corners and centre) to return required swing to the nominal
11.00°. See the
[combined rest-angle trim and shaft offset study](OFFSET_MITIGATION.md#combined-rest-angle-trim-and-shaft-offset-issue-464).

Run `python3 tools/arm_sensitivity.py --spline-offset-sweep [--swing DEG] [--shaft-offsets MM,...]`
to report each pad's rest clearances and required swing with the horn seated
one tooth off in either direction. See the
[spline seating study](OFFSET_MITIGATION.md#horn-spline-seating-and-shaft-offset-issue-266).

Run `python3 tools/arm_sensitivity.py --spline-teeth-sweep [--swing DEG] [--spline-teeth COUNT,...]`
to sweep stated horn spline tooth counts around the `#266` 25-tooth
assumption (default 20, 25 and 30 teeth as analysis inputs) at nominal
geometry and report the angular step per tooth and each pad's flat and
out-tilted rest clearances, first touch and required swing for a one-tooth
seating error in either direction. See the
[horn spline tooth count study](OFFSET_MITIGATION.md#horn-spline-tooth-count-issue-456).

Run `python3 tools/arm_sensitivity.py --pad-tilt-sweep [--swing DEG]` to
compare required swing across the default 81-row grid at adhesive pad tilts
from 0° to 1°, with and without seating cancellation at the pad midpoint.
See the [adhesive pad tilt study](OFFSET_MITIGATION.md#adhesive-pad-tilt-and-seating-offset-issue-254).

Run `python3 tools/arm_sensitivity.py --seating-fraction-sweep [--swing DEG] [--seating-fractions FRACTION,...]`
to sweep stated bracket seating-cancellation fractions (default 0%, 25%, 50%,
75% and 100% as analysis inputs) across the default 81-row grid and report the
required swing range and in-window fraction inside the existing 11–15° tuning
window at each fraction. See the
[seating-cancellation fraction study](OFFSET_MITIGATION.md#seating-cancellation-fraction-sweep-issue-400).

Run `python3 tools/arm_sensitivity.py --tape-tolerance-sweep [--swing DEG] [--tape-thicknesses MM,...]`
to sweep stated adhesive tape thicknesses around the nominal 1 mm foam case
(default 0.8, 0.9, 1, 1.1 and 1.2 mm as manufacturing-tolerance analysis
inputs, distinct from the `#228` foam ageing axis) and report shaft distance,
rest clearances, first touch, required swing, and the 27-row grid swing range
and in-window fraction inside the existing 11–15° tuning window. See the
[adhesive tape thickness tolerance study](OFFSET_MITIGATION.md#adhesive-tape-thickness-tolerance-issue-424).

Run `python3 tools/arm_sensitivity.py --felt-compression-sweep [--swing DEG]`
to compare effective pad radius, rest clearances, first touch, required swing
and wall-directed force projection at three modeled felt thicknesses. See the
[arm pad felt compression study](OFFSET_MITIGATION.md#arm-pad-felt-compression-issue-261).

Run `python3 tools/arm_sensitivity.py --thickness-stack-sweep [--swing DEG] [--tape-thicknesses MM,...] [--felt-thicknesses MM,...]`
to sweep foam tape thickness (default 0, 0.25, 0.5, 0.8, 0.9, 1, 1.1 and
1.2 mm spanning `#228` foam ageing and `#424` tape tolerance) and remaining
arm pad felt thickness (default 2, 1.5 and 1 mm from `#261`) together as
stated analysis inputs at nominal geometry, reporting how the two thickness
contributions stack on rest clearances, first touch, required swing and
wall-directed force projection. See the
[combined foam tape and pad felt thickness study](OFFSET_MITIGATION.md#combined-foam-tape-and-pad-felt-thickness-issue-440).

Run `python3 tools/arm_sensitivity.py --plate-protrusion-sweep [--swing DEG] [--plate-offsets MM,...]`
to report flat and out-tilted rest clearances, first touch and required swing
at plate offsets of −1, 0 and +1 mm from the U0 measurement by default.
Positive protrusion shifts the whole servo assembly toward the rocker in
the model, with the same effect on these outputs as a positive shaft-offset
delta. See the [wall plate protrusion study](OFFSET_MITIGATION.md#wall-plate-protrusion-issue-280).

Run `python3 tools/arm_sensitivity.py --bracket-creep-sweep [--swing DEG] [--creep-months MONTHS,...] [--creep-drifts MM,...]`
to compare required swing growth and margin changes for hypothetical bracket
drift away from the wall at nominal geometry. The default analysis inputs
evaluate 0, 0.5 and 1.0 mm at both 6 and 12 months. See the
[adhesive bracket creep study](OFFSET_MITIGATION.md#adhesive-bracket-creep-issue-346).

Run `python3 tools/arm_sensitivity.py --plate-dome-sweep [--dome-heights MM,...]`
to compare flat and out-tilted rest clearances and first-touch swing for both
pads at nominal arm geometry. The default analysis inputs are 0, 0.5, 1.0 and
1.5 mm of outward rise at the rocker centre. The model adds the rise to each
pad's flat and out-tilted contact faces while holding the bracket and arm
fixed. Parentheses show changes from zero dome. A negative first-touch swing
means the pad is already past the out-tilted face at rest in the model.

Run `python3 tools/arm_sensitivity.py --rocker-pivot-offset-sweep [--swing DEG] [--pivot-offsets MM,...]`
to report flat and out-tilted rest clearances, first-touch swing and required
swing for both pads at nominal arm geometry. The default analysis inputs are
−4, −2, 0, +2 and +4 mm along the rocker face, with positive toward the upper
pad. The model estimates opposite shifts in the two out-tilted faces using
the nominal rise at the rest pad height. Both pads use the zero-offset
press depth at the selected swing as their target.

Run `python3 tools/arm_sensitivity.py --vertical-offset-sweep [--swing DEG] [--vertical-offsets MM,...]`
to report flat and out-tilted rest clearances, first-touch swing and required
swing for both pads at nominal arm geometry for stated vertical offsets of
the servo centre above and below rocker-centre height (default −3, −1.5, 0,
+1.5 and +3 mm as analysis inputs). See the
[vertical centre offset study](OFFSET_MITIGATION.md#vertical-centre-offset-issue-378).

Run `python3 tools/arm_sensitivity.py --dome-vertical-sweep [--swing DEG] [--dome-heights MM,...] [--vertical-offsets MM,...]`
to sweep plate dome height (default 0, 0.5, 1.0 and 1.5 mm) and servo centre
vertical offset (default −3, −1.5, 0, +1.5 and +3 mm) together as stated
analysis inputs at nominal arm geometry, reporting flat and out-tilted rest
clearances, first-touch swing and required swing for both pads. See the
[combined plate dome and vertical centre offset study](OFFSET_MITIGATION.md#combined-plate-dome-and-vertical-centre-offset-issue-408).

Run `python3 tools/arm_sensitivity.py --arm-radius-sweep [--swing DEG]`
to compare rest clearances, first touch, required swing and wall-directed
force projection for arm radii of 24–28 mm around the nominal 26 mm.
See the [arm radius study](OFFSET_MITIGATION.md#effective-arm-radius-issue-285).

Run `python3 tools/arm_sensitivity.py --asymmetric-pad-radius-sweep [--swing DEG] [--radius-diffs MM,...]`
to report flat and out-tilted rest clearances, first touch and required swing
for the upper and lower pads separately at nominal geometry for stated
pad-radius differences (default −2, −1, 0, +1 and +2 mm on the upper pad as
analysis inputs). See the
[asymmetric pad radius study](OFFSET_MITIGATION.md#asymmetric-pad-radius-issue-370).

Run `python3 tools/arm_sensitivity.py --horn-tolerance-sweep [--swing DEG] [--horn-tolerances MM,...]`
to report effective radius, flat and out-tilted rest clearances, first touch,
required swing and wall-directed force projection at the required swing for
stated horn hole position tolerances around the nominal R = 26 mm (default
−0.5, −0.25, 0, +0.25 and +0.5 mm as analysis inputs, distinct from the
`#285` arm-radius redesign axis). See the
[horn length tolerance study](OFFSET_MITIGATION.md#horn-length-tolerance-issue-416).

Run `python3 tools/arm_sensitivity.py --arm-flex-sweep [--swing DEG] [--flex-deflections DEG,...]`
to report effective swing, first touch, required swing and both angular
margins at nominal geometry for illustrative printed-arm deflections.
See the [printed arm flex study](OFFSET_MITIGATION.md#printed-arm-flex-issue-318).

Run `python3 tools/arm_sensitivity.py --horn-flex-sweep [--swing DEG] [--horn-twists DEG,...]`
to report effective swing loss, required swing and first-touch and full-press
margin changes at nominal geometry for illustrative servo-horn torsional twists.
See the [servo horn torsional flex study](OFFSET_MITIGATION.md#servo-horn-torsional-flex-issue-362).

Run `python3 tools/arm_sensitivity.py --command-lag-sweep [--swing DEG] [--lag-fractions FRACTION,...]`
to compare effective swing, first touch and travel margins at hold start
for assumed servo lag at nominal geometry. The
[command lag study](OFFSET_MITIGATION.md#servo-command-lag-issue-323) defines the inputs.

Run `python3 tools/arm_sensitivity.py --rocker-stiffness-sweep` to compare
first touch, required swing and wall-directed force projection at nominal
geometry and torque for illustrative press-depth multipliers.
See the [rocker stiffness study](OFFSET_MITIGATION.md#rocker-stiffness-issue-293).

Run `python3 tools/arm_sensitivity.py --travel-scale-sweep [--swing DEG] [--travel-scales SCALE,...]`
to compare target press travel, first touch, required swing and wall-directed
force projection at nominal geometry and torque for stated multipliers on
required press travel (default 0.8, 1.0, 1.2 and 1.5 as analysis inputs).
See the [required press travel scale study](OFFSET_MITIGATION.md#required-press-travel-scale-issue-393).

Run `python3 tools/arm_sensitivity.py --torque-scale-sweep [--swing DEG] [--torque-scales SCALE,...]`
to report scaled torque, tangential pad force and wall-directed force
projection at nominal geometry for illustrative servo torque scales.
See the [servo torque scale study](OFFSET_MITIGATION.md#servo-torque-scale-issue-300).

Run `python3 tools/arm_sensitivity.py --worst-corner` to compare nominal,
adverse and favourable reach across the studied shaft offset, foam thickness,
felt compression, pad tilt, plate protrusion and rest-angle error. The table
reports required swing and both [bench tuning margins](OFFSET_MITIGATION.md#bench-tuning-margins-issue-235)
at the nominal 11° swing. The corners use the two edges of the 1° pad tilt
without seating cancellation. `n/a` indicates an unreachable threshold.

Add `--axis-ranking` to append a one-axis-at-a-time ranking to the corner
summary. Each row moves one input from nominal to the same adverse endpoint
used in the combined corner. The table shows the resulting required swing
and full-press margin loss, which equals the increase in required swing from
nominal. Losses are sorted largest first. The combined corner is evaluated
with all six inputs varied together.

Run `python3 tools/arm_sensitivity.py --monte-carlo` for 10,000 draws with seed
351. Each draw independently samples all six corner-study axes from uniform
distributions over their studied ranges. These ranges are descriptive analysis
inputs. The full-press target is the nominal depth at 11°. The report gives the
fraction of all draws within the existing 11–15° tuning window, the unreachable
count, and the minimum, quartiles, median and maximum required swing among
reachable draws. A second summary applies the [#216 bracket seating cancellation](OFFSET_MITIGATION.md#option-2---bracket-seating-variation-existing---print-tols)
to the same draws. Full seating cancellation removes the shaft, foam and
print displacement at the bracket center (print offset is nominal in this
view). Sampled felt compression, pad tilt, plate protrusion and rest-angle
error still contribute to required swing.

<a name="correlated-monte-carlo"></a>

Add `--correlated-draws` (or `--shaft-tilt-correlations CORR,...`, values from
−1 to 1, default `0,0.5,0.9`) to append a correlated shaft-offset vs pad-tilt
table alongside the independent case. The stated correlations are descriptive
analysis inputs, not measurements. Each correlation uses the same seed 351 base
draws and preserves both uniform marginals via a Gaussian copula while keeping
the other four axes independent; correlation `0` uses the base draws unchanged
and reproduces the independent Monte Carlo output exactly. Under `#216` full
seating cancellation, shaft offset is removed at the bracket center, so the
mitigated distribution is unchanged across stated shaft-tilt correlations.

<a name="tolerance-axes-monte-carlo"></a>

Add `--tolerance-axes` (or `--horn-tolerances MM,...` and/or
`--tape-thicknesses MM,...`, default `−0.5` to `+0.5` mm and `0.8` to `1.2` mm
from the [horn length tolerance study](OFFSET_MITIGATION.md#horn-length-tolerance-issue-416)
and [adhesive tape thickness tolerance study](OFFSET_MITIGATION.md#adhesive-tape-thickness-tolerance-issue-424))
to append an eight-axis Monte Carlo summary alongside the six-axis case, both
unmitigated and with `#216` bracket seating cancellation (plus a correlated
eight-axis table if `--correlated-draws` or `--shaft-tilt-correlations` is also
given). The tolerance ranges are descriptive analysis inputs, not measurements.
The eight-axis draws reuse the same seed 351 six-axis base draws and add
independent uniform draws for horn length tolerance (shifting effective
`pad_radius` around nominal 26 mm) and adhesive tape thickness (contributing
`tape − 1` mm to `shaft_y` alongside the foam axis). Holding horn length
tolerance at `0` mm and tape thickness at `1` mm (`--horn-tolerances 0 --tape-thicknesses 1`)
reproduces the six-axis Monte Carlo distribution exactly. Under `#216` full
seating cancellation, shaft offset, foam thickness and adhesive tape thickness
tolerance displacement are removed at the bracket center, while felt
compression, pad tilt, plate protrusion, rest-angle error and horn length
tolerance still contribute to required swing.

<a name="rest-trim-mitigation-monte-carlo"></a>

Add `--rest-trim-mitigation` (optionally with `--rest-trims DEG,...`, default
`-3` to `3` deg; the minimum and maximum set the range) to `--monte-carlo` to
append a rest-angle trim mitigation view. A deliberate servo rest-angle trim
(the trim axis from `--rest-trim-sweep`) is drawn uniformly within the range
and added to the upper rest-angle error, and the view reports the in-window
fraction and required-swing distribution both unmitigated and with `#216`
seating cancellation. The trim draw is taken after the seed 351 base draws, so
the existing outputs are unchanged, and a `0` to `0` range reproduces them
exactly. The range is a descriptive analysis input, not a recommended setting.

<a name="mc-axis-ranking-monte-carlo"></a>
Add `--mc-axis-ranking` to `--monte-carlo` to append a per-axis contribution
ranking of the required-swing spread. Using the same seed 351 base draws, each
of the six studied axes is held at its nominal value in turn (shaft offset,
foam thickness and the tilt, plate and rest-angle errors at 0; felt at its
uncompressed value) while the others stay drawn, and the interquartile range
and population standard deviation of required swing across reachable draws are
compared with the all-axes-drawn spread. Axes are ranked by standard deviation
reduction, unmitigated and with `#216` seating cancellation (where shaft offset
and foam thickness contribute nothing). It extends the `--worst-corner
--axis-ranking` grid-corner ranking to the Monte Carlo distribution; no new
random draws are taken, so the existing outputs are unchanged. Reductions need
not sum to the total spread because axes interact. This is descriptive analysis
only.

<a name="mc-cancel-fraction-monte-carlo"></a>
Add `--mc-cancel-fraction` (optionally with `--cancel-fraction-range LOW,HIGH`,
percent, default `0,100`) to `--monte-carlo` to append a per-unit seating
cancellation view. Each draw also draws a `#216` bracket seating-cancellation
fraction uniformly within the range (after the seed 351 base draws, so existing
outputs are unchanged) and the required-swing distribution and in-window
fraction are reported next to fixed-fraction rows (0, 25, 50, 75 and 100 percent)
evaluated on the same base draws, using the `--seating-fraction-sweep` model.
A `0,0` range reproduces the unmitigated table and `100,100` the full
cancellation table exactly. The range is a descriptive analysis input, not a
measurement or a recommended setting.

<a name="mc-delta-fractions-monte-carlo"></a>
Add `--mc-delta-fractions` to `--monte-carlo` to append the fraction of the
seeded draws whose required swing is at or below each integer tuning delta from
11 to 15 degrees, unmitigated and with full seating cancellation. The view reuses
the existing seed 351 draws and takes no new random draws, so the existing
outputs are unchanged and repeated runs are byte-identical. Unreachable draws are
never covered and stay in the denominator. The fractions are cumulative and
consistent with the reported quartiles (for example, a delta below the median
covers under half of the draws). This is descriptive analysis only; it does not
change any design value, firmware constant or criterion.

See the [U6 bench study results in the session runbook](SESSION_RUNBOOK.md#bench-study-results)
for a summary of the extended Monte Carlo results.

`tools/bench.sh help` lists the subcommands and options. The default `FQBN`
is `esp32:esp32:esp32`. Upload commands require an explicit port and a typed
`UPLOAD` confirmation. With `BENCH_DRY_RUN=1` they build and prompt, then print
the upload command. Follow the quickstart for when to use each sketch.

## Saved records and packets

Use `python3 -B tools/session_recorder.py` to guide a U4, U5 or U6 recording and
create or resume the shared U4–U6 journal. See the [recorder guide](U4_U6_SESSIONS.md)
for the CLI, recovery and handoff.

| Unit and command | Saved inputs and report | Exit codes |
|---|---|---|
| U2 and U3 · `python3 tools/bench_log.py u2 capture.txt` (or `u3`) | One UTF-8 serial capture per run. Use `-` or omit the file for stdin. See the [serial log notes](BENCH_QUICKSTART.md#analyze-a-saved-u2-or-u3-serial-log) for capture boundaries and timestamps. | `0` complete serial sequence, `1` incomplete, `2` invalid arguments or unreadable log, `3` serial STOP. |
| Restore · `python3 tools/restore_log.py restore.txt` | One UTF-8 serial capture taken after `tools/bench.sh flash-main`, a file or `-` (or no file) for stdin. Applies the `bench_log.py` boot, sleep and reset rules, and expects at most one planned power-on banner, then `[boot]`, then `[sleep]` and nothing else. See the [restore log notes](BENCH_QUICKSTART.md#analyze-a-saved-restore-log). | `0` boot then sleep, `1` incomplete, `2` invalid arguments or unreadable log, `3` STOP. |
| U2 · `python3 tools/u2_packet.py meta.json capture.txt [restore.txt]` | UTF-8 metadata JSON and saved U2 capture, plus an optional saved `flash-main` restore log that `restore_log.py` checks. Prints the references and the U2 log analysis, and with a restore log its analysis and a combined outcome (STOP beats incomplete). A restore log never makes a run physical, and `synthetic=true` still exits `4`. A `SYNTHETIC` marker in either file requires `synthetic=true`. | `0` complete serial sequence, `1` incomplete, `2` invalid input, `3` serial STOP, `4` synthetic example. |
| U3 · `python3 tools/u3_packet.py meta.json capture.txt` | UTF-8 metadata JSON and saved U3 capture. Prints the references, reported observations and U3 log analysis. | `0` complete serial sequence, `1` incomplete, `2` invalid input, `3` serial STOP, `4` synthetic example. |
| U4 · `python3 tools/u4_current.py record.json` | UTF-8 JSON file or `-` for stdin. Analyzes steady current using the [U4 record format](BENCH_QUICKSTART.md#analyze-a-saved-u4-record), which covers configurations `a`, `b` and `c` (or `"c": "not built"`), five readings per measured configuration, and optional timer and usage data. | `0` pass, `1` conditional, `2` missing or invalid input, `3` fail. |
| U4 · `python3 tools/u4_packet.py record.json` | One saved UTF-8 JSON file in the same U4 format, with a required top-level boolean `synthetic`. Prints configuration and instrument details, photo references, any reported production firmware restoration, and the `u4_current.py` report. | `0` pass, `1` conditional, `2` missing or invalid input, `3` fail, `4` synthetic example. |
| U5 · `tools/bench.sh u5-calc round.csv` | One [U5 CSV](BENCH_QUICKSTART.md#u5---battery-adc-calibration-about-30-45-min), with optional `--cal C`, `--ratio R` and measured resistances via `--rtop OHM --rbot OHM`. Add `--verify` for the remeasured round. | `0` candidate calculated or verification passed, depending on mode. `1` invalid input, `3` verification fail or voltage stop, `4` voltage stop in candidate mode. |
| U5 · `python3 tools/u5_packet.py meta.json round1.csv round2.csv` | UTF-8 metadata JSON plus initial and remeasured CSVs with distinct contents, in that order. Runs the calculator on both rounds and prints Markdown with the input and output hashes and calculator exits. A real pass prints a proposed constants diff. | `0` real verification pass, `2` invalid or incomplete, `3` fail or stop, `4` synthetic example. |
| U6 · `python3 tools/u6_record.py record.json` | UTF-8 JSON file or `-` for stdin. The [U6 record sheet](U6_RECORD.md#validate-a-saved-record) gives the fields, including the press boot log or its reference. | `0` recorded criteria met, `2` invalid or incomplete, `3` recorded fail or stop. |
| U6 · `python3 tools/u6_packet.py meta.json record.json` | UTF-8 metadata JSON and saved U6 record. Prints the references and the U6 validator report. | `0` recorded criteria met, `2` invalid or incomplete, `3` recorded fail or stop, `4` synthetic example. |

Packets take saved files. U4 takes a single record with the `synthetic` flag
in the record itself. U2, U3, U5 and U6 take a separate metadata JSON object
with a required boolean `synthetic`. The following text fields are nonblank
strings.

- **U2** requires `commit`, `board`, `port`, `photo` and
  `production_restore_log`.
- **U3** requires the U2 fields plus `u2_record`, `stage_b_checklist`, `video`,
  `first_press_direction` (viewed from the horn side) and `supply`.
- **U5** requires `schema` set to `u5-packet/1`, the text fields `meter_model`,
  `supply_model` and `wiring_photo`, the measured `r_top_ohm` and `r_bot_ohm`,
  and the build values `initial_adc_cal`, `initial_divider_ratio`,
  `verify_adc_cal` and `verify_divider_ratio`. `initial_csv_sha256` and
  `verify_csv_sha256` are optional for the packet itself. The packet checks
  that the verification build matches the candidate from the initial round.
- **U6** accepts optional `photo` and `video` references. The press boot log
  or its reference belongs in the record JSON.

Packet references and U4's `timer.flash_main_restored` confirmation are
operator-supplied. `restore_log.py` is the only tool that reads a restore log. Only
`u2_packet.py`, given an optional saved log, runs it; no other packet or the index does. Review the referenced photos, videos and restore logs
separately. A complete U2 or U3 serial sequence establishes the order of the
log events. LED activity, horn motion and the
other physical observations still need the operator's confirmation.

## Evidence checks

| Command | Inputs and check | Exit codes |
|---|---|---|
| `python3 tools/evidence_index.py index.json` | UTF-8 `bench-evidence-index/1` JSON with a boolean `synthetic`, explicit statuses for U2–U6 and artifact entries whose paths are relative to the index directory. Checks the files, optional SHA-256 pins, minimum artifact kinds and counts, and the U2, U3, U4 and U6 analyzer results. | `0` valid real index with every unit recorded (which can include fail or conditional), `1` valid real index with units marked `not_run` or `incomplete`, `2` invalid or inconsistent input, `4` valid synthetic index. |
| `python3 tools/evidence_index.py index.json --u5-meta meta.json` | Adds a U5 bundle reference check. The metadata schema and synthetic flag must match the U5 packet format and index respectively. Each round hash must identify exactly one eligible indexed U5 CSV, the rounds must identify distinct files, and `wiring_photo` must match an eligible indexed U5 photo path. | Uses the index exit codes. A reference mismatch returns `2`. |
| `python3 tools/u5_crosscheck.py index.json meta.json` | Validates the index and matches the two U5 CSVs by `initial_csv_sha256` and `verify_csv_sha256` in the metadata, then runs the U5 packet to check the recorded U5 outcome. The synthetic flags must agree when the packet is checked. | `0` real U5 pass agrees, `1` U5 `not_run` or `incomplete` even in a synthetic index (packet skipped), `2` invalid or disagreeing inputs, `3` real U5 fail agrees with packet fail or stop, `4` checked synthetic example. |
| `python3 tools/evidence_hash.py index.json --out NEW.json` | Validates the index with `evidence_index.py`'s checks first, then copies it to the new file `NEW.json` (same directory as the index, never overwritten) with a `sha256` added only to artifacts that have none. Existing pins are kept; a wrong or null pin, or any invalid index, is refused with no output. Statuses, paths, kinds, labels and times are copied unchanged, and no status or criterion is set. | `0` new index written, `2` invalid input, existing or misplaced output. Re-run `evidence_index.py` on the result for the index verdict. |

For U4, the index analyzes the saved record with `u4_current.py`. See the
[evidence index reference](EVIDENCE_INDEX.md) for artifact requirements and
what still needs human review. Bundle inspection checks references.
The U5 cross-check runs the calculator through the packet and compares the
outcome. A file's presence or hash confirms availability or byte identity,
respectively. The operator attests to what the file shows and where it came
from.

## Synthetic limits

- Set `"synthetic": true` in the U4 packet record or in the metadata for
  U2, U3, U5 and U6 packets. For a synthetic evidence index, set
  `"synthetic": true` in the index and in every artifact entry. Synthetic
  artifacts in a real index cannot satisfy its evidence requirements for
  `pass`, `fail` or `conditional`.
- Packet tools check for the literal `SYNTHETIC` in the first 1 KiB of the
  saved U2/U3 capture, U4 record, either U5 CSV or the U6 record. The
  evidence index checks each artifact the same way. A marker paired with a
  real label is invalid. U6 also rejects a top-level `"synthetic": true`
  in the record when the metadata says `"synthetic": false`. The marker
  and labels depend on honest reporting.
- Exit `4` from a packet or evidence tool identifies a format example,
  including when its underlying analyzer reports a pass. A physical bench
  result requires observations from a real run. Invalid inputs can still
  return `2`. The standalone log and record analyzers and raw `u5-calc` can
  report ordinary results on samples. In raw `u5-calc` candidate mode, exit
  `4` means a voltage stop.

## Host-only synthetic tests

These tests run on the host with Python 3 (the firmware test also needs `g++`).
They open no serial port, flash nothing and touch no hardware. Hosted CI
(`.github/workflows/checks.yml`, read-only token) does not run them.

| Command | What it exercises | Limits |
|---|---|---|
| `python3 tools/test_synthetic_bundle_e2e.py` | A generated synthetic U2–U6 bundle through every packet tool and the evidence index. Checks that it ends as a synthetic example (exit `4`), that relabelling it real is refused, and that a real artifact in a synthetic index is refused. | Tests tool behavior on made-up files. It does not show that any physical run passed. |
| `python3 tools/test_firmware_safety.py` | Compiles the production sketch with `g++` against simulated inputs in `firmware/tests/test_safety.cpp`. See the [firmware notes](../firmware/README.md). | Does not check switch placement, one-way travel, manual operation during power loss or a power stage fault. |
| `python3 tools/test_restore_log.py` | The restore log analyzer on made-up captures, including the stop cases and isolated-mode loading. | Tests tool behavior on made-up logs. It does not show that any board was restored. |
| `python3 tools/test_cad_manifest_check.py` | The CAD manifest check on edited copies of its inputs. | Checks table consistency only, not part fit. |
| `python3 tools/test_serial_capture.py` | `serial_capture.py` against a stub `arduino-cli` and a plain file as the port, plus a pseudo-terminal for the direct read: arguments, timestamps, the time bound, no overwrite and no shell. | Opens no real serial port; says nothing about a real board or monitor. |
| `python3 tools/test_stage_a_run.py` | Exercises s0–s5 on a pseudo-terminal, including upload prompts, bounded retries, observations, stops, interrupt cleanup, recovery, restore-only and rehearsals. | Uses a stub `arduino-cli`, canned logs and a plain file or FIFO for the port. |
| `python3 tools/test_stage_b_run.py` | Exercises b0–b11 on a pseudo-terminal: prerequisite failures, typed gates and port, the upload hand-off, bounded captures and retries, tap and observation stops, the combined file, power gates and interruptions. | Uses a stub `arduino-cli`, canned serial data, saved synthetic logs and plain files for the ports. It opens no real port and shows nothing about any wiring, servo, supply or board. |
| `python3 tools/test_session_recorder.py` | Checks the U4–U6 recorder core in temporary directories, including typed inputs, STOP and restore, file integrity, recovery and offline packet dispatch. | Uses synthetic inputs and makes no bench measurement. |
| `python3 tools/test_u4_session.py` | Exercises U4 gates, sample windows, stops, timer restore and handoff with scripted answers and the offline packet tool. | Uses synthetic fixtures. |
| `python3 tools/test_u5_session.py` | Exercises U5 setup gates, typed points, stops, resume, both calculator rounds, packet and restore handoff with scripted answers. | Uses synthetic fixtures. |
| `python3 tools/test_u6_session.py` | Exercises U6 setup gates, the auto-cycle and 5 V warnings, stops, resume, the 20-cycle trial, packet verdicts and restore handoff with scripted answers. | Uses synthetic fixtures. |
| `python3 tools/test_evidence_hash.py` | `evidence_hash.py` on made-up indexes: only missing hashes added, existing pins and all other fields unchanged, wrong or null pins and invalid indexes refused, no overwrite. | Tests tool behavior on made-up files. It does not show that any evidence is genuine. |

CI runs the other synthetic tool tests, `tools/check_cad.sh` and the firmware
compile and battery tests. The test files above, the packet, checklist and
evidence-bundle tests and the index test are run locally; the firmware README
lists the full command. Passing them changes no pass or stop criteria.
