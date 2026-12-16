# U6 record sheet - light-switch pusher tuning (design v1)

Fill in during bench unit U6 (see ASSEMBLY.md section 5). One sheet
per servo/arm combination. Pass line (fixed in advance): 20/20
consecutive toggles on the dummy rocker, rest clearance positive on
both sides, no double toggles.

## Setup

- Date / operator:
- Servo model and source (owned / cart item):
- Horn used (disc / cross / single) and screw fixing:
- Felt thickness on pads (mm):
- Rig layout check: shaft 37 mm from the dummy face plane, pads over
  X = 10..21 mm right of centre: OK / adjusted (note)

## Direction check

- Bench sketch direction A presses: upper / lower (circle one)
- => `LIGHT_UPPER_PRESS_SIGN` for the firmware: +1 / -1

## Tuning runs (per direction)

| Run | Direction | Swing (deg) | Toggles OK / tries | Pad drag at rest? | Notes |
|---|---|---|---|---|---|
| 1 | upper |  |  |  |  |
| 2 | lower |  |  |  |  |
| 3 | upper |  |  |  |  |
| 4 | lower |  |  |  |  |

## Final values

- Tuned swing, upper (deg) / lower (deg):
- Rest clearance at the tuned setup: upper side (mm) / lower side (mm):
- Tip force on the kitchen scale (N), upper / lower:
- 20 consecutive auto-cycle toggles: __ / 20, double toggles: __
- Servo supply during the runs (USB / separate 5 V), any ESP32 reset
  or brown-out seen: yes / no (if yes, note the supply and the log)
- Boot log captured during a press: yes / no (attach or paste)

## Outcome

- Pass / fail against the lines above:
- Proposed firmware values (if reported by the validator):
  `LIGHT_PRESS_DELTA_DEG` = __, `LIGHT_UPPER_PRESS_SIGN` = __
- CAD or layout corrections needed before the wall trial:

## Validate a saved record

Run `python3 tools/u6_record.py record.json` (`-` reads standard input). Example UTF-8 JSON:

```json
{
  "direction_a": "upper", "upper_press_sign": 1, "swing_deg": [13, 13],
  "trials": 20, "toggles_ok": 20, "double_toggles": 0, "manual_ok": true,
  "pad_drag": false, "clearance_mm": [0.8, 0.7], "force_n": [3.2, 3],
  "supply": "separate 5 V", "reset_seen": false, "boot_log_captured": true, "boot_log": "press-serial.txt"
}
```

Pairs are upper/lower. Count exactly one toggle per successful cycle in a consecutive run.
`manual_ok` means normal effort and full travel at rest. Supply is `USB` or `separate 5 V`.
`reset_seen` includes brown-outs. `boot_log` records the press log text or its attachment name.

Exits 0 on a complete bench pass, 2 for incomplete or invalid records, and 3 for an established fail or stop in a complete record.
The validator also prints each measured tip force as a ratio to the documented estimates
(legacy servo figure about 5.5 N, whose derivation is unreconciled in `docs/LIGHT_SWITCH.md`, and 2-4 N rocker, both unverified). This is descriptive only: it adds no
threshold or criterion, and synthetic data never establishes a physical result.
A passing record with a common whole-degree swing in the firmware tuning range (11–15 deg) yields a proposal.

## Reading the kitchen-scale force

The "Tip force" field is a descriptive bench reading, not a criterion:

- A scale reads only the load normal to its platform (grams; N = g x
  0.00981). With the pad pressed flat on the platform that is the contact
  normal, and the servo's tangential force at the pad is a different
  quantity (see `docs/LIGHT_SWITCH.md`).
- Friction between the felt and the platform (and later the rocker face)
  is not recorded in the repo, so a reading is not converted back to servo
  torque or to a rocker margin here. The platform is also stiffer and
  flatter than a tilting rocker.
- The legacy 5.5 N figure is unreconciled: it is not a derived normal
  force and not a target. The 2-4 N rocker figure is unverified. The
  validator's ratios to both are descriptive only and add no pass or fail
  line; the toggle count on the dummy rocker remains the pass line above.
- Record the reading as taken (state which side, and the swing used) so it
  can be compared later; do not adjust it toward 5.5 N.
