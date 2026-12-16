# Light-Switch Pusher Design (Issue #7)

Status: design v1 (2026-11-28), updated with the measured target switch
(bench unit U0, Issue #17). Design v0 assumed a single press point; the
target rocker turned out to be a seesaw type, so v1 uses a two-spoke arm
that presses the upper and lower halves alternately. Values still marked
TBD are fixed on the bench (U6) or at the wall trial.

## Scope and safety

- A 9 g servo physically presses a wall light-switch rocker, in the same
  spirit as a commercial switch bot. Pressing toggles the light.
- Manual operation always wins: in the rest position the pusher arm does
  not touch the rocker, and a finger can operate the switch normally at
  any time. This clearance is a hard requirement, because a small servo's
  gear train cannot be back-driven easily when unpowered.
- The project safety requirements apply unchanged: remote operation is
  lock-only for the door unit, no remote unlock path exists anywhere in
  the system, and WiFi is used only to send low-battery notifications
  (no receive path).
- Nothing is wired into the switch or the mains. The device sits outside
  the switch plate and can be removed without a trace.

## Target switch (measured 2026-11-28)

- Plate: 70 x 120 mm (standard Japanese 1-gang wide plate; height read
  directly against the ruler, width confirmed by ratio to the rocker).
- Rocker: a single wide rocker (Panasonic Cosmo-series style, with the
  pilot-lamp dot), about 46 x 92 mm, seesaw pivot at its centre. The
  face sits about 9 mm proud of the wall (plate face about 6 mm).
- The rocker toggles by pressing the upper half in or the lower half
  in; end travel is about 3 mm at the ends (to be confirmed at the wall
  trial). Pressing near the centre does nothing - the pivot is there.
- Surroundings: open wall on the right of the plate; a door frame is
  close on the left. The unit mounts on the right side.

## Mechanism (v1)

- The servo shaft is horizontal and parallel to the wall, at the height
  of the rocker centre, about 37 mm out from the wall. The pads cover
  about 10-21 mm right of the rocker centre, where the wide rocker can
  be pressed reliably.
- Placement note: on an SG90 the output shaft is offset from the centre
  of the body length by about 5 mm (clones differ). The bracket places
  the body so the shaft lands on the 37 mm design distance
  (shaft_offset_y in the CAD, to be confirmed on the actual unit).
- The arm has two spokes at about +/-45 deg from the wall-pointing
  direction, with disc pads at 26 mm radius. A press swings the servo
  about 11-15 deg toward one side: that side's pad meets the rocker
  half at about 15-17 mm from the centre and drives it in (see the
  stroke budget). Each swing toggles the light; there is no pull-back
  mechanism.
- At the rest (centre) position both pads clear the rocker face (about
  2.6 mm to the flat face, about 1.4 mm to a fully out-tilted half),
  so manual operation is unobstructed (hard requirement).
- Firmware parameters: the v0 values (rest 20 deg, push 75 deg in
  `firmware/door_lock.ino`) are superseded by this geometry - centre
  rest with about +/-11-15 deg presses, hold 300 ms. The exact angles
  are set during bench tuning (U6) and updated in the firmware then.

## Stroke budget (v1)

Geometry: shaft centre 37 mm out from the wall, rocker face at 9 mm,
spoke radius R = 26 mm, spokes at +/-45 deg at rest, disc pads of
radius 5 mm carrying a 2 mm felt layer, i.e. an effective pad radius
of 7 mm in every figure below. (History: the first v1 draft used a
rectangular pad and pad-centre math; the first render disproved it,
and an independent review then caught that the felt layer and the
servo shaft offset were missing from the budget - both are in now.)

- Rest clearance: the pad surface's closest point to the wall is
  37 - (26 * cos(45 deg) + 7) = about 11.6 mm, i.e. about 2.6 mm clear
  of the flat rocker face and about 1.4 mm clear of a fully out-tilted
  half (face about 10.2 mm at the pad height). Manual operation is
  unobstructed; the gap is fine-tuned with printed shims (1 mm steps),
  not by firmware angles alone.
- Press: the pad first touches the out-tilted half at a swing of about
  5 deg and drives it about 1.75 mm by a swing of about 11 deg, which
  matches the travel the press point (15-17 mm from the pivot) needs
  to toggle: about 1.1 mm to flat plus over-travel. With 1 mm foam
  tape under the bracket (shaft at 38 mm) the same travel needs about
  14 deg. The swing is a bench-tuned parameter (U6, range 11-15 deg),
  so print tolerances and tape thickness land inside the tuning range.
- Force estimate (open, see the discrepancy note): an SG90-class servo
  is nominally about 1.8 kg cm at 4.8 V, giving about 0.69 kg (about
  6.8 N) tangentially at the 26 mm pad (force at the pad centre, along
  its arc; it is not the force on the rocker). The earlier text here said
  "the component normal to the rocker face at the contact angle is about
  5.5 N" and the margin of about 1.4-2.7x was built on that. Re-derived
  in `tools/arm_sensitivity.py` (a disc touches the face plane directly
  below its centre, so the contact normal is the face normal at every
  swing; spoke angle from the wall direction is 45 deg at rest and
  about 34 deg at the 11 deg swing):
  - Projection of the 6.8 N on the wall direction: 6.8 sin(phi) = about
    3.8 N at the 11 deg swing (about 4.4 N at first touch, 5 deg; 4.8 N
    at rest). 5.5 N is not reachable this way: it would need phi = 54 deg.
  - The 5.5 N matches 6.8 cos(phi) at phi of about 36 deg (swing about
    9 deg), i.e. the component along the face, not normal to it. Its
    original derivation was not recorded, so that is a likely mix-up, not
    a confirmed one.
  - Neither projection is the real contact force. Statics (the contact
    force acts along the face normal at lever R sin(phi) about the shaft;
    sliding friction mu adds lever R cos(phi) + 7 mm) gives
    N = T / (R sin(phi) + mu (R cos(phi) + 7 mm)): about 12 N with no
    friction at 34 deg, about 7.6 / 6.1 / 4.1 N at mu 0.3 / 0.5 / 1. No
    friction value is recorded, so N is not determined here; the rig
    reading (U6) is the evidence. It also ignores the rocker tilt and the
    real stall torque.
  - The "about 5.5 N" in the U6 docs and `tools/u6_record.py` is kept
    unchanged as a legacy figure (so the printed ratios are unchanged)
    until this is decided; it should not be read as a derived normal
    force. Wide rockers of this type press with roughly 2-4 N (TBD,
    measured on the rig), and the margin is therefore not established
    (for scale, 3.8 N against 2-4 N is about 1.0-1.9x).
  If the rig shows a shortfall, a shorter spoke variant raises the force
  at the cost of press margin; re-check the geometry before adopting it.

## Pusher arm (v1)

- Two-spoke printed arm over the stock servo horn; the spline itself
  is not printed. The centre screw is the primary fixing, as with
  stock horns; the hub's servo-side face has a stepped recess
  (disc-horn pocket and shaft-boss recess) and four diagonal slots
  for horn screws where the horn provides them. Spokes at about
  +/-45 deg, disc pads (radius 5 mm, 10 mm wide, flush with the
  servo-side face) at 26 mm radius, arm thickness 4 mm, printed on
  the Adventurer 3 (PLA/PETG for v1).
- Pad faces carry a 2 mm silicone or felt layer: protects the rocker
  and absorbs over-travel. The layer is included in the stroke
  budget above (effective pad radius 7 mm).
- No mechanical stop is fitted in v1: the wall-bracket layout keeps
  the whole swing region clear of bracket parts, and press depth is
  bounded by the tuned firmware swing (about 11 deg) and the servo's
  own torque.
- CAD for the arm and the wall bracket: Issue #18
  (`cad/light_switch/arm_two_spoke.scad`, `wall_bracket.scad`); the
  bench-rig arm (single spoke, PR #10) stays as the rig's
  force-measurement tool.

## Mounting (reversible)

- Primary (v1): removable adhesive strips (re-peelable type) on the flat
  wall beside the switch plate, on the right side (the left side is
  close to a door frame); bracket back about 60 x 80 mm. The servo is
  held by two zip ties through slots in the base and shelf, plus an
  end cheek; gussets stiffen the shelf root. Only the servo
  unit (target under 50 g) sits on the wall; the ESP32 and battery box
  live in a separate case connected by a cable, so battery changes do
  not disturb the mount.
- Note: the bench-rig bracket (PR #10) is centred on the rocker and
  would overlap the 70 x 120 mm switch plate on the wall; the wall
  bracket is a separate variant (Issue #18) whose adhesive pad sits
  beside the plate and whose servo hub reaches over the rocker edge.
- Candidate (v2): a bracket sharing the switch plate frame screws.
  Japanese 1-gang mounting frames use an 83.5 mm screw pitch as the
  standard, but the actual screw type and pitch on the target plate
  must be confirmed first. Not used in v1; if adopted, work stays on
  the cosmetic plate only and never touches terminals or wiring.
- No new holes, no wall modification. Removal is peel-only for v1.
  Test the adhesive on a small inconspicuous area first: weak wallpaper
  can tear on removal.

## Parameters from the target switch

| Parameter | Value | Source |
|---|---|---|
| Plate width x height | 70 x 120 mm | Photo + ruler (2026-11-28) |
| Rocker count / type | 1, wide seesaw, centre pivot | Photo |
| Rocker width x height | about 46 x 92 mm | Photo ratios to the plate |
| Rocker face protrusion | about 9 mm (plate face about 6 mm) | Side photo + ruler |
| Clear space | Right side open; door frame close on the left | Photo |
| Rocker press travel and force | about 3 mm at the ends (est.); force TBD | Bench measurement (U6) |

## Bench rig (before any wall mounting)

- The bracket and arm are fixed to a board; a dummy rocker stands in
  for the real switch so the stroke and force can be measured without
  the wall. From v1 the dummy matches the real rocker: 46 x 92 mm
  paddle, centre pivot, about 3 mm end travel (Issue #13).
- Push force is measured by pressing the tip against a kitchen scale.
- A bench-only sketch (`tools/light_servo_bench/`) repeats one press
  cycle every few seconds using the same angles as the firmware, so the
  geometry can be tuned without flashing the full firmware.

## Acceptance criteria (fixed before testing)

- 20 consecutive presses toggle the (dummy, then real) rocker 20 times.
- At rest, the switch can be operated by hand with normal effort and
  full travel.
- Removal of the v1 mount leaves no trace.
- No double toggles from a single press cycle.

# Light-press state behaviour (design v1) - draft section for docs/LIGHT_SWITCH.md

The pusher is open-loop: it cannot sense which half of the rocker is
in. It therefore tracks the last side it pressed and alternates. This
section fixes what happens when that memory and the real rocker can
disagree, so the behaviour is specified rather than accidental.

## State and rules

- The next side to press is kept in RTC memory and survives deep
  sleep. It flips only after a press completes.
- After a full power loss (battery change, brown-out reset of RTC
  memory), the state initialises to "upper". The first press after
  power returns is always an upper press.
- A press is a toggle only if the tracked side matches reality.
  Where it does not, the press lands on the half that is already in:
  nothing changes (no double toggle is possible - the pad cannot
  push an in-half further in a harmful way, travel is about 1.75 mm
  against the rocker's own stop), and the tracked state flips, so
  the following press is correct again. Worst case is one missed
  toggle, self-correcting on the next activation.

## Cases

| Situation | Next press | Result |
|---|---|---|
| Normal alternation | Opposite of last press | Toggles |
| Someone toggled the light by hand | Tracked side (now wrong) | No change; state flips; next press toggles |
| Power restored after battery change | Upper | Toggles if the lower half was in; otherwise no change once, then normal |
| Press interrupted mid-travel (power cut) | Same side again (state flips only on completion) | Retries the intended toggle |

## Bench tests (with U3/U6)

1. From a known rocker state, run 4 activations: expect toggle,
   toggle, toggle, toggle.
2. Toggle by hand between activations: expect at most one no-change
   press, then normal alternation resumes.
3. Power-cycle the ESP32 between activations: expect the next press
   to be an upper press, with at most one no-change press before
   normal alternation resumes.

No firmware change is implied by this draft: the Issue #26 firmware
already implements these rules; this section documents them and adds
the tests.
