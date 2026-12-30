# Bench quickstart - units U1 to U6 (light-switch side)

[Start here for the first USB connection and staged wiring](BENCH_WIRING.md).
See the [bench tools index](BENCH_TOOLS.md) for preflight, checklists, record
packets, evidence checks and their exit codes, and the
[end-to-end session runbook](SESSION_RUNBOOK.md) for the Stage A through U6
flow and the battery-operation handoff.

Short, self-contained sessions for the owner. Each one says what you need,
what to run, what you must do by hand, the pass line, when to stop, and
what to send back. Nothing here touches the door-lock (MG946R) side.
Times are estimates, not measurements, and the first setup of tools, ports
or wiring may add time.

Helper script: `tools/bench.sh help`. It only automates builds, uploads and
one calculation. **It cannot measure anything**: currents, voltages, forces,
clearances and toggle counts are read by you from the instruments and rig.
It never installs software and never uploads without the port named and the
word `UPLOAD` typed in. Temporary builds (U2, U5 and the optional U4 timer-peak step) are made from copies; the
tracked source is never edited.

## Common facts (from the firmware, `firmware/door_lock.ino`)

| GPIO | Use | Wiring the firmware expects |
|---|---|---|
| 14 | 9 g servo signal | direct; servo power 5 V from a separate supply, GND shared with the ESP32; never the 3.3 V pin |
| 33 | light button (wake) | button from **3.3 V** to the pin (pressed = HIGH); internal pull-down is enabled by the firmware |
| 32 | lock button | not used here; leave unconnected |
| 35 | door sensor | **external 10 kOhm pull-down to GND** (input-only pin). Tied low = "door open": the lock sequence then refuses to run, which is what we want |
| 36 | lock-state microswitch | **external 10 kOhm pull-up to 3.3 V** (input-only pin); unused on the bench but keep it defined |
| 34 | battery divider | 3.3 V ADC input; design divider R_TOP 120 kOhm / R_BOT 100 kOhm, ratio 2.20 |
| 27 | servo-power FET gate | HIGH = on. The FET is not needed for U1-U6 below; leave unconnected if it is not built |
| 2 | status LED (on board) | blinks 1/2/3 times after a battery check |

- Ordinary behaviour: the board deep-sleeps and wakes from the light button,
  the door pin, the lock button, or a 6 h timer. A button that is **held**
  high when the board goes to sleep wakes it again at once, so tap, do not hold.
- The light servo alternates sides; the first press after a full power loss
  is the "upper" side (`docs/LIGHT_SWITCH.md`).
- If an upload stalls at "Connecting...", hold the board's BOOT button until
  the upload starts (some ESP32 boards need this).
- Serial monitor: 115200 baud, `tools/bench.sh monitor PORT`. Find the port
  with `tools/bench.sh ports`. Quit the monitor before uploading.
- `docs/ASSEMBLY.md` used to say GPIO33 is tapped to GND; the firmware wakes
  on HIGH (3.3 V), so that line is corrected in the same change.

Parts for the whole series: ESP32 board and 9 g servo (exact models not
recorded: photograph the board's markings and the servo label), USB data
cable, jumper wires, two 10 kOhm resistors, one push button, the two divider
resistors, a multimeter (with a current range reaching below 0.2 mA), an
adjustable 4-7 V supply, a separate 5 V supply for the servo, a kitchen
scale, and the printed set A.

---

## U1 - compile (about 15 min, no hardware)

Needs: computer with `arduino-cli`, the `esp32:esp32` core and `ESP32Servo`
(verified versions 4.0.0 and 3.2.1; install steps in `firmware/README.md`).

```sh
tools/bench.sh doctor
tools/bench.sh u1
```

Pass: `doctor: OK` and `U1: both sketches compile` (production firmware and
`tools/light_servo_bench`). Optional extra: `./tools/build_check.sh` (also
runs the host tests; needs `g++`).
Stop: a missing core or library, or any `FAIL`. Do not install by guessing;
send the output.
Send back: the full output of both commands (text), the `FQBN` used if you
changed it, and your OS version.

## U2 - flash, first boot, 60 s timer wake (about 15 min)

Needs: ESP32 board and USB cable only. **No servo, no battery.** Jumper
GPIO35 to GND (so the timer-wake lock check sees "door open" and never moves
anything); GPIO34 is left floating, so the battery percentage printed is
meaningless - ignore the number.

```sh
tools/bench.sh ports
tools/bench.sh u2 PORT        # temporary 60 s build; asks you to type UPLOAD
tools/bench.sh monitor PORT
```

Manual: if the monitor shows nothing, press the board's EN/reset button once.
Afterwards re-flash the real build: `tools/bench.sh flash-main PORT`.

Pass (what the firmware prints; log lines are in Japanese):
1. After reset: `[boot] 電池 NN%`, the on-board LED blinks 1-3 times, then
   `[sleep] deep sleep へ移行します`.
2. About 60 s later, with no button pressed: `[timer] 電池 NN% / ...`,
   then `[lock] ドアが開いているため施錠しません`, then `[sleep]` again
   (a `[notify] ... スキップ` line may appear; that is the unconfigured stub).
3. The same again 60 s after that.
Time two consecutive `[timer]` lines with a stopwatch or the monitor's
timestamps and report the number.
Stop: no output at all, repeated `[boot]` lines without ever reaching
`[sleep]`, the board getting hot, or any `[lock]` line other than the one
above.
Send back: the monitor text from reset to the second `[timer]` line, the
measured interval, a photo of the board and its wiring, the board marking.

### Analyze a saved restore log

After `tools/bench.sh flash-main PORT`, save the monitor text through `[sleep]`
and run `python3 tools/restore_log.py restore.txt` (`-` for stdin). It uses the
boot, sleep and reset rules above and expects at most one planned power-on
banner, then `[boot]`, then `[sleep]`, and nothing else. Like `bench_log.py`, it
strips a leading host timestamp and keeps the serial message even when that
timestamp is impossible (for example `99:99:99`); restore checks use no timing.

- `0` means that sequence is present.
- `1` means `[boot]` or `[sleep]` is missing or out of order.
- `2` means invalid arguments or a log read error.
- `3` (`STOP`) flags a second `[boot]`, a ROM reset other than the one planned
  power-on, brownout, an unexpected `[lock]` line, a deep-sleep wake banner, or a
  `[timer]` line, which suggests the 60 s build is still loaded.

The 60 s build prints the same boot and sleep lines, so exit `0` cannot show
which build is running. Confirm that `flash-main` was run and finished. The
tool does not feed the Stage B flag or the evidence index. `python3
tools/u2_packet.py meta.json capture.txt restore.txt` optionally runs it on the
saved log and combines the outcomes; the log is still serial evidence only.

## U3 - wiring, wake, light servo (about 30 min)

Needs: the production firmware, the servo with the plain horn only (no arm,
nothing in its swing path), the button, the two 10 kOhm resistors.

Wire per the table above: servo signal to GPIO14; servo V+ from the separate
5 V supply, servo GND to supply GND **and** to ESP32 GND; GPIO33 button to
3.3 V; GPIO35 10 kOhm to GND; GPIO36 10 kOhm to 3.3 V; ESP32 powered by USB.

```sh
tools/bench.sh flash-main PORT
tools/bench.sh monitor PORT
```

Manual: tap the GPIO33 button for under a second, wait for `[sleep]`
(a few seconds), tap again. Do four taps. Then unplug the USB cable, plug it
back in, and tap once more.
Pass (firmware behaviour): each tap wakes the board and the horn goes to the
centre (90 deg), swings about 12 deg to one side, holds about 0.3 s and
returns; the log says `[light] ... 上側` then `下側` alternately; no movement
without a tap; the first tap after the USB power cycle is `上側` again.
Stop: servo buzzing against a stop, servo or board getting hot, an ESP32
reset during a press, a press repeating while the button is released.
Send back: the monitor text of all five taps, a photo of the wiring, a short
video of two taps with the horn visible, which way the first press turned
(clockwise or anticlockwise seen from the horn side), and the supply used.

### Analyze a saved U2 or U3 serial log

Run `python3 tools/bench_log.py u2 capture.txt` (or `u3`). Use `-` for stdin.
Python 3.8+ is sufficient. Save one UTF-8 run per file, through the final
`[sleep]`. For U3, keep the `[boot]` and `[sleep]` after the USB power cycle.
The initial U3 boot/sleep is optional if the capture starts at the first tap.

- `0` (`COMPLETE`) means the expected serial sequence is present in order.
- `1` (`INCOMPLETE`) identifies the first missing, out-of-order, or extra step.
- `2` means invalid arguments or a log read error.
- `3` (`STOP`) flags an unexpected lock message, repeated boots without sleep,
  or reset evidence such as an unexpected `[boot]`, ROM reset, or brownout.
  Normal ESP32 deep-sleep wake banners and planned power-ons are allowed.

Unknown or malformed lines are counted and skipped. Supported host prefixes
are `[YYYY-MM-DD HH:MM:SS]` (Arduino CLI `monitor --timestamp`) and
`HH:MM:SS` with optional fractional seconds and `->`. Timer-to-timer intervals
are descriptive and require comparable, nondecreasing timestamps; an
interval from a timestamp without a fractional part is marked as having about
1 s resolution. Verify LED
activity, servo motion, and physical stop signs separately by observation.

### Save a timestamped capture with serial_capture.py (optional)

Instead of `tools/bench.sh monitor PORT`, you can save the log with
`tools/serial_capture.py`; its output is what `bench_log.py` reads. It uploads
nothing and checks nothing. Notes that apply to every use below:

- The serial port allows one reader at a time: quit any other monitor first,
  and do not run an upload while a capture is running.
- `--out` must be a new file (an existing file is refused, never overwritten);
  use a fresh name for each run.
- Start capture after the upload. Use `--reset` to capture a fresh boot. If it
  fails, press EN/reset once after capture starts. Omit `--reset` between taps
  to preserve board state. USB serial drivers can still toggle lines on open.
- The `--seconds` values below are only a suggested procedure so that the
  capture covers the steps, not a pass criterion. Judge the result from the
  log with `bench_log.py` and your own observation.

```sh
# U2: after "tools/bench.sh u2 PORT". Two timer wakes take about 130 s; allow margin.
python3 tools/serial_capture.py --port PORT --out u2-capture.txt --seconds 180 --reset
python3 tools/bench_log.py u2 u2-capture.txt

# After U2: restore the real build, then confirm [boot] ... [sleep].
tools/bench.sh flash-main PORT
python3 tools/serial_capture.py --port PORT --out restore-capture.txt --seconds 30 --reset
python3 tools/restore_log.py restore-capture.txt

# U3: start before the first tap, then do the taps and the USB power cycle by hand.
python3 tools/serial_capture.py --port PORT --out u3-capture.txt --seconds 300
python3 tools/bench_log.py u3 u3-capture.txt
```

For U3 the USB cable is unplugged during the power cycle. The monitor will
probably end early then (exit `1`, partial file kept). Start a second capture
with another file name and `--reset` after re-plugging. Neither part alone is expected to
complete `bench_log.py u3`: the first lacks the post-power-cycle `[boot]` and
`[sleep]`, and the second lacks the taps. Keep both originals unchanged, then
make a new analysis file from copies, in capture order, and analyze that:

```sh
# Check the first file ends with a newline, or the last and first lines will join.
# Pick a name that is not in use; "set -C" (noclobber) makes ">" refuse to
# overwrite an existing file in any POSIX shell, and the "test -e" stops early.
test -e u3-combined.txt && echo "u3-combined.txt exists; choose another name" || {
  (set -C; cat u3-capture.txt u3-capture-2.txt > u3-combined.txt) &&
  python3 tools/bench_log.py u3 u3-combined.txt
}
```

If it reports the name exists, use a different one (for example
`u3-combined-2.txt`) in both places; never delete or reuse an earlier combined
file just to make the command run. The combined file is a derived working copy;
the originals remain the record.
Concatenation hides the unplugged gap, so the result shows the serial order
only, not that the gap was a single power cycle. Judge that from your own
observation.

`restore_log.py` checks the restore capture (see
[Analyze a saved restore log](#analyze-a-saved-restore-log)); it cannot show
which build is running.

## U4 - deep-sleep current (about 30-45 min)

Needs: a multimeter on a current range that resolves 0.01 mA (a min/max or
peak-hold function helps), a supply feeding the board through the meter, USB
for flashing only, and the board flashed with the **production firmware
(6 h timer)**.

**The steady deep-sleep readings (a, b, c) must be taken with the production
build.** The temporary 60 s build (`u2`) wakes every 60 s, i.e. inside the
>= 1 min settle and again inside the 5 min observation, so it would corrupt
the steady value. Do not use it until all steady readings are done.

```sh
tools/bench.sh flash-main PORT   # production firmware; asks you to type UPLOAD
tools/bench.sh monitor PORT      # confirm [boot] ... [sleep], then quit the monitor
```

If the board still carries the U2/U5 build, `flash-main` is required first.
With the 6 h timer the board sleeps through the whole observation; nothing
should wake it. A `[boot]`/`[timer]` line or a current burst during
observation means a wake source is active (see GPIO35 below): stop and report.

**GPIO35 (door sensor) must be defined LOW** for every U4 measurement: keep
the external 10 kOhm pull-down to GND and, for U4, also jumper GPIO35 straight
to GND (no current flows; it is an input-only pin, so this is safe). Floating
or HIGH wakes the board through the door-pin wake, which would be mistaken
for sleep current. GPIO36 keeps its 10 kOhm pull-up to 3.3 V; GPIO33 and
GPIO32 have no button pressed.

**USB and power transitions** (never USB and a pin supply at the same time):
1. Flash and check the monitor with USB only; no supply on 5 V/VIN/3V3.
2. Quit the monitor, unplug USB, then connect the supply through the meter
   (meter on the high range, or bypassed, for start-up).
3. To flash again: switch the supply off and disconnect it from the board
   (and the meter), then plug in USB. Never re-plug USB "just to look".

Lock side not connected.

Three established configurations, measured in this order (each one is the
previous one plus parts; change parts only with the supply off):
- **(a) Board alone**: voltage divider, servo-power FET circuit and servo all
  removed.
- **(b) Divider restored**: (a) plus the GPIO34 battery divider (R_TOP/R_BOT)
  connected to the supply.
- **(c) FET + servo restored, servo unpowered**: (b) plus the GPIO27 FET
  circuit and the servo connected, with the servo's own 5 V supply off. If
  the FET circuit has not been built, do (a) and (b), report "(c) not built",
  and do not substitute another circuit.

Per configuration (production firmware, USB removed):
1. Power the board from the supply through the meter. Start with the meter
   on a high current range or bypassed (start-up draws far more than sleep).
   Write down the supply path (which pin: 5 V/VIN or 3V3, any regulator or
   diode in between) and the supply voltage at the board.
2. Let the board boot and go to sleep (the LED blinks after power-up, then
   stops), then wait at least 1 minute.
3. Switch to the sensitive range (only now), observe 5 minutes. Record the
   steady value, or the range if it moves; take a reading every minute.
4. If readable, note the on-board LED state (power LED lit or not) and the
   LDO/regulator marking.

Pass line (`docs/POWER_BUDGET.md`), applied to the steady sleep reading: 0.2
mA or less passes; above 0.2 up to 1.0 mA is conditional; above 1.0 mA fails.
Stop: any reading above 1.0 mA (report it, do not try to fix the board), a
meter fuse blown, or a reading that never settles.

### Optional, only after all steady readings: timer peak (60 s build)

Do this in **one** configuration, the last one you measured: (c), or (b) if
(c) is not built. No rewiring, so the readings stay comparable. Skip it if
the meter cannot catch short peaks; then write "not measurable".

1. Supply off, disconnect it from the board, plug in USB (transition above).
2. `tools/bench.sh u2 PORT` (temporary 60 s build; type UPLOAD), confirm
   `[sleep]`, quit the monitor, unplug USB.
3. Reconnect the supply through the meter, wait for the first sleep, then
   record the peak current and duration of the 60 s timer wake (peak hold,
   min/max or a scope). GPIO35 stays tied to GND, so the wake only checks the
   battery and goes back to sleep. Do not use these 60 s readings as the
   steady value.
4. **Restore the production firmware**: supply off and disconnected, USB in,
   `tools/bench.sh flash-main PORT`, confirm `[boot]`/`[sleep]`, then USB out.
   The board must not be left on the 60 s build.

Send back: a table per configuration (a, b, c or "not built") with wiring
description, supply path and voltage, meter and range, steady reading or
range with the per-minute readings, LED/LDO notes, plus a photo of each
configuration; separately, the optional timer peak and duration with the
configuration it was measured in (or "not measurable"/"skipped"), and
confirmation that `flash-main` was run afterwards.

### Analyze a saved U4 record

Run `python3 tools/u4_current.py record.json` (`-` for stdin) with UTF-8 JSON.
The following synthetic example also works with `python3 tools/u4_packet.py record.json`.

```json
{
  "synthetic": true,
  "a": {
    "wiring": "Board alone", "photo": "a.jpg", "supply_path": "VIN via diode", "supply_v": 5,
    "meter": "Bench DMM", "meter_range": "20 mA", "steady_ma": 0.2,
    "readings_ma": [0.2, 0.2, 0.2, 0.2, 0.2]
  },
  "b": {
    "wiring": "Divider restored", "photo": "b.jpg", "supply_path": "VIN via diode", "supply_v": 5,
    "meter": "Bench DMM", "meter_range": "20 mA", "steady_ma": 0.2,
    "readings_ma": [0.2, 0.2, 0.2, 0.2, 0.2]
  },
  "c": "not built"
}
```

Include the supply pin and any regulator or diode in `supply_path`. Use `[low,
high]` for a reported steady range, and fill in `led` and `ldo` when readable.
Include `a`, `b` and `c` entries. Use `"c":"not built"` when applicable. The highest
steady value sets the band. Exit codes are 0 pass, 1 conditional, 2 missing/invalid, 3 fail.
Optional `timer` is `"skipped"`, `"not measurable"`, or an object with
`configuration`, `peak_ma`, `duration_s` and `flash_main_restored` (true).
`configuration` is the last one measured (`"c"`, or `"b"` when `"c":"not built"`),
`peak_ma` is in mA and `duration_s` in seconds (both above 0), for the 60 s timer wake.
Sensitivity treats the steady extremes as pack drain and uses firmware capacities.
Set both `light_presses_per_day` and `notifications_per_day` in `usage` to include
event placeholders and four timer wakes/day from [the power budget](POWER_BUDGET.md).
The output states its assumptions (nominal capacity, no derating or self-discharge,
steady value held for 24 h, placeholder event costs) and breaks each mAh/day figure
into sleep, timer, light and notification parts. It is descriptive arithmetic, not a
measured lifetime, and a synthetic record never establishes a physical result.

## U5 - battery ADC calibration (about 30-45 min)

Needs: adjustable supply, multimeter, the actual divider resistors fitted
(R_TOP from supply+ to GPIO34, R_BOT from GPIO34 to GND), ESP32 on USB with
GND shared with the supply. Before wiring, measure R_TOP and R_BOT with the
meter (out of circuit) and write down the **actual** values; the design
values are 120 kOhm and 100 kOhm (ratio 2.20, about 3.0 V at the pin for
6.6 V). Connect the supply only after GND is common.

Measurement points: **4.0, 4.5, 5.0, 5.5, 6.0, 6.6 V**. At each point record
the meter voltage at the pack input (divider top), the meter voltage at the
GPIO34 pin (to GND), and **three** `[u5] volts=` readings (press the board's
EN button three times).

CSV, one row per point (a header and `#` comment lines are fine; see
`tools/samples/` for synthetic examples):

```
meter_pack_v,adc_pin_v,serial1,serial2,serial3
```

Two rounds, using the same six points both times:

```sh
# round 1: tracked ADC_CAL (1.00)
tools/bench.sh u5 PORT
tools/bench.sh monitor PORT
tools/bench.sh u5-calc round1.csv --rtop <ohm> --rbot <ohm>   # prints the ADC_CAL candidate

# round 2: temporary build with the candidate, then remeasure ALL six points
tools/bench.sh u5 PORT --cal <candidate>       # --ratio <R> only if you also want a DIVIDER_RATIO candidate
tools/bench.sh monitor PORT
tools/bench.sh u5-calc round2.csv --verify --cal <candidate>
```

Method: per point the reading is the median of its three serial values; the
ADC_CAL candidate is the build's ADC_CAL times the **median of the six
per-point ratios meter / reading** (not a least-squares fit). The candidate is
not a result: it must be built and all six points remeasured. The calculator
also prints the median meter/pin ratio and warns above 3.0 V (stops above
3.3 V) at the pin. `--ratio` is supported by both the build and the
calculator; if used, record both numbers (the build prints them).

Pass: in round 2, every remeasured point's error (median reading minus
meter) is within 0.10 V (`RESULT: PASS`). Round-1 errors never count.
`--verify` also lists each point's residual (median reading minus meter) as
within/outside that same line, with its assumptions (meter taken as true, no meter
uncertainty added). It is descriptive only, changes no criterion, and synthetic data
never establishes a physical result.
The constants themselves are changed by the PM, not by you. Re-flash the real
build afterwards (`flash-main`). `tools/test_u5_calc.sh` runs the calculator
on synthetic data (pass and fail cases).
Stop: a pin voltage above 3.3 V (check the divider and supply before
continuing), no `[u5]` lines, or `RESULT: FAIL` (report the tables; do not
retry with other points).
Send back: both CSVs, both `u5-calc` outputs, the candidate and any ratio
used, the measured R_TOP and R_BOT, the meter and supply models, and a photo
of the wiring.

Optional packet: `python3 tools/u5_packet.py meta.json round1.csv round2.csv`
reruns `u5-calc` on both rounds and prints one Markdown packet (inputs and
outputs with SHA-256, exit codes). `meta.json` holds exactly `schema`
(`u5-packet/1`), `synthetic`, `r_top_ohm`, `r_bot_ohm`, `meter_model`,
`supply_model`, `wiring_photo` (a name; the photo is not opened),
`initial_adc_cal`, `initial_divider_ratio`, `verify_adc_cal`,
`verify_divider_ratio`, and optionally `initial_csv_sha256`/`verify_csv_sha256`.
The round-2 build must be the round-1 candidate (or the matching candidate for
the measured ratio), else the rounds are reported out of order. The pass line
is `u5-calc --verify` unchanged. Exit 0 real pass (a proposed constant diff is
printed; firmware is not edited), 2 invalid, 3 fail or stop, 4 synthetic
(never a pass). Tests: `python3 tools/test_u5_packet.py` (synthetic, hosted CI).

## U6 - printed rig, direction, swing, force, 20/20 (assembly about 30 min + measurement about 30 min)

Needs: printed set A, assembly per `docs/ASSEMBLY.md` sections 1-4 (felt on
the pads, horn fitted with the servo at rest), separate 5 V servo supply
(USB alone can brown out), a kitchen scale, and a copy of
`docs/U6_RECORD.md`.

```sh
tools/bench.sh u6 PORT        # bench sketch; asks you to type UPLOAD
tools/bench.sh monitor PORT
```

**Warning: the bench sketch auto-cycles.** The servo goes to the centre at
power-up and then presses, alternating A and B, every 4 s, with no pause
command. The only stop is removing servo power or USB. Keep hands and cables
clear. Serial keys: `a`/`b` single press, `+`/`-` swing by 2 deg, `r` report.
Afterwards re-flash the real build (`flash-main`).

Manual steps and pass lines (`docs/U6_RECORD.md`, `docs/LIGHT_SWITCH.md`):
1. Direction: press `a` once. If the upper pad presses the upper half,
   direction A is "upper" and `LIGHT_UPPER_PRESS_SIGN` is +1; if it presses
   the lower half, it is -1 (bench A = rest + swing; firmware upper =
   rest + sign x swing).
2. Swing: bench default is 11 deg (firmware default 12); raise in 2 deg steps
   with `+` if a press falls short (expected 11-15 deg).
3. Rest clearance: at rest both pads must clear the paddle on both sides
   (nominal about 2.6 mm with felt; record the measured value) and the paddle
   must move by hand through its full travel.
4. Tip force: press the pad on the kitchen scale at the tuned swing; record
   grams (legacy design figure about 5.5 N, unreconciled
   in docs/LIGHT_SWITCH.md; rocker needs roughly 2-4 N).
5. 20 consecutive auto-cycle presses on the dummy: 20/20 toggles, no double
   toggles, no pad drag at rest. Count by eye or on video.
Pass: all of step 5 and step 3 hold.
Stop: a pad touching the bracket or dragging at rest, the arm hitting
anything, servo stall or buzz, or an ESP32 reset (record the log and the
supply, then stop; that separates power from mechanics).
Send back: the filled U6 record sheet, photos of the rig, the rest
clearance on both sides and the scale reading, a video of 20 cycles, and the
boot log captured during a press.
