# Assembly guide - light-switch pusher (design v1)

How to assemble the bench rig and the wall unit for design v1
(`docs/LIGHT_SWITCH.md`). Printing comes first (`PRINTING.md`, print
set A). Nothing here needs the lock (MG946R) side, which is on hold.

## Parts and tools

Printed: wall bracket, two-spoke arm, dummy rocker box, dummy rocker
paddle. Hardware: SG90-class servo with its horn set and centre
screw, an M3 screw long enough to span the 55 mm outside width of the
dummy rocker box at the pivot, a pen-class compression spring for
the dummy rocker, two zip ties, 2 mm felt or silicone sheet, bench
board (about 300 x 200 mm) and wood screws, re-peelable adhesive
strips for the wall trial. Electronics for the bench: ESP32 dev
board, jumper wires, USB cable; a separate regulated 5 V supply is
recommended for loaded servo tests (USB alone can brown out).

## 1. Dummy rocker

1. Put the spring in the box's lower pocket, lay the paddle over it,
   and pass the M3 screw through the box ears and the paddle's centre
   hole. Tighten only until the paddle pivots without play.
2. Check by finger: both halves press in about 3 mm at the ends and
   the spring returns the paddle. This dummy stands in for the real
   seesaw rocker in every bench test.

## 2. Bench rig layout

The wall bracket doubles as the rig mount. On the bench board:

1. Draw a vertical centre line for the dummy rocker. Screw the dummy
   box down with its paddle centre on the line. The paddle face sits
   9 mm proud of the real wall, so the "wall plane" (Y = 0 for the
   layout below) is 9 mm behind the paddle face.
2. The bracket's shaft must sit 37 mm in front of the wall plane
   (28 mm in front of the paddle face) at the paddle centre's height,
   with the pads covering X = 10..21 mm to the right of the centre
   line. In practice: fix a straight batten parallel to the paddle
   face with its front edge on the wall plane (9 mm behind the paddle
   face), butt the bracket pad's back face against it, and set the
   pad's left edge 38 mm right of the centre line,
   its vertical centre on the paddle centre height. Screw the pad
   down through its four holes.
3. Sanity check before powering: turn the arm by hand through its
   swing. At rest both pads must clear the paddle face (about 2.6 mm
   nominal, felt included); neither pad may touch the bracket.

## 3. Servo and arm

1. Power the servo from the bench sketch first and let it sit at its
   rest command (90 deg) - this centres the output shaft. Fit the
   disc horn onto the spline in that position, horn face level.
2. Stick the 2 mm felt onto both pad faces of the printed arm and
   trim to the disc outline.
3. Slide the arm over the horn: the stepped recess in the hub seats
   over the horn and shaft boss. Fix with the servo centre screw;
   add horn screws through the diagonal slots if the horn has them.
4. Lay the servo into the bracket base on its side, shaft toward the
   rocker, body end against the cheek. Loop two zip ties through the
   base/shelf slots (one at each marked position) over the body and
   pull snug - firm, not crushing.
5. Direction check (decides `LIGHT_UPPER_PRESS_SIGN` in the
   firmware): with the bench sketch, command a single press in
   direction A. If the upper pad presses the upper half, direction A
   is "upper"; note the result for the firmware setting.

## 4. Wiring for the bench

- Servo signal: GPIO14. Servo power: 5 V and GND (separate supply
  preferred; share GND with the ESP32). Do not power the servo from
  the ESP32's 3.3 V pin.
- Light button (bench): GPIO33 to a push button or a jumper tapped
  to 3.3 V (the firmware wakes on HIGH and enables the pin's internal
  pull-down), only as a wake/trigger substitute while testing. Tap,
  do not hold: a pin still HIGH at sleep wakes the board again.
- Door pin GPIO35 needs an external 10 kOhm pull-down to GND and
  lock-state pin GPIO36 an external 10 kOhm pull-up to 3.3 V (both are
  input-only pins). Step-by-step bench sessions: `BENCH_QUICKSTART.md`.
- Everything else (battery divider, lock servo, reed and micro
  switches) belongs to the bench units in the PM bench guide, not to
  this assembly.

## 5. First run and tuning (bench unit U6)

1. Flash `tools/light_servo_bench/` (design v1 version). With the
   serial commands, set the press swing to the nominal 11 deg and
   run single presses both ways: each must visibly toggle the dummy.
2. Run the auto cycle: 20 consecutive toggles, 20 successes is the
   pass line. If a press falls short, raise the swing in 2 deg steps
   (expected range 11-15 deg); if a pad drags at rest, check the rig
   layout before touching the swing.
3. Tip force: press the pad against a kitchen scale at the tuned
   swing and note the reading (legacy design figure about 5.5 N, derivation
   unreconciled, see docs/LIGHT_SWITCH.md; the rocker needs roughly 2-4 N).
4. Record the tuned swing on each side and the direction-A result. For a
   passing bench record, the [U6 validator](U6_RECORD.md#validate-a-saved-record)
   proposes `LIGHT_PRESS_DELTA_DEG` and `LIGHT_UPPER_PRESS_SIGN` only when
   both sides used the same whole-degree swing in the tuning range.

## 6. Wall trial

Only after U6 passes: mount the bracket with re-peelable strips
beside the real switch (right side), repeat the 20/20 toggle check
on the real rocker, confirm manual operation at rest, and confirm
the unit peels off without a trace - the acceptance criteria in
`docs/LIGHT_SWITCH.md`.
