# Design study - thumb-turn (samturn) adapter

Status: **study only**. The lock side of this project is on hold by
the owner's decision; this document collects the design thinking so
that work can start quickly if the owner resumes it. No firmware,
CAD, or bench work for the lock is authorised by this study.
Revised after an independent review, which changed the working
hypothesis (see "Adapter options").

## What has to move

A Japanese residential thumb-turn (the inside knob of a door lock)
must rotate from the unlocked to the locked position, typically
about 90 degrees (some types 60 or 180). The actuator is the MG946R
(nominal stall torque about 10-12 kg cm at 6 V - see the derating
notes in the torque budget), mounted on the door face, driving a
printed adapter that acts on the knob.

**First check before anything else:** many Japanese locks have an
anti-burglar thumb-turn (push-in-and-turn, side button, free-spinning
clutch, or a removable knob). A plain rotary adapter cannot operate
the push-in or button types at all. The type on the target door
decides whether this project is feasible in this form.

## Non-negotiable requirements (from the project charter)

1. Remote operation is lock-only; there is no remote unlock path -
   and the mechanism must be physically unable to drive the knob
   toward unlock, not merely not commanded to.
2. Manual operation always wins: with the servo unpowered the knob
   must turn by hand with no meaningful added resistance.
3. On fault or battery depletion the mechanism falls free (no
   lockout, no one trapped, and the physical key from outside must
   still work - on most locks the key turns the thumb-turn with it).
4. Lock completion is detected (end-of-travel microswitch sensing
   the knob/deadbolt side, not the servo or adapter), not assumed.

## The central problem: backdrive

An MG946R is a high-reduction metal-gear servo. Coupled rigidly to
the knob, its gear train resists being back-driven: turning the knob
by hand (or by the outside key) means turning the whole gear train
and motor. Any always-coupled adapter therefore works against
requirements 2 and 3, and a seized gear or a jammed adapter could
fix the knob entirely. This, not grip strength, is the primary
design driver, and it is why the working hypothesis below is a
one-way, non-coupled pusher.

## Adapter options

| Option | Principle | Assessment |
|---|---|---|
| A. Fork (two prongs) | Prongs straddle a bar/lever knob and push it around | Rejected as drawn: returning the fork to its park position drives the knob back toward unlock, violating requirement 1 physically. Survives only as option E's geometry |
| B. Cup with internal ribs | Cup over an oval knob, ribs engage its flats | Always coupled - backdrive problem; rattles or adds friction. Not preferred |
| C. Clamp ring | Split ring clamped on the knob rim | Always coupled, plus clamp friction and a loose screw. Rejected |
| D. Replacement knob | Printed knob on the original spindle with a servo interface | Does NOT fix a torque shortfall (servo torque and lock load are unchanged), and a failed printed hub could disable manual locking entirely. Last resort only, with the reversibility/rental question answered first |
| E. One-way push lever (lost-motion) | A single finger pushes the knob only in the lock direction, then returns along a path the rotated knob no longer occupies | **Working hypothesis.** Nothing is coupled at rest: manual resistance zero, physically cannot unlock, gear seizure cannot fix the knob (the finger is parked clear). Needs the knob to present a pushable face (bar/lever knobs suit it best) |
| F. Offset ring drive | A ring around the knob driven from a side-mounted servo | Keeps the knob's grip free and the servo out of the hand's way, but the ring is still coupled unless combined with a one-way element; keep as a variant if E's geometry fails |

Misalignment between the servo axis and the knob axis causes binding
losses in any coupled variant; if a coupled variant is ever used, an
Oldham-style coupling or generous clearances are required, and the
knob must remain graspable - a servo parked coaxially in front of
the knob blocks the hand, which alone can fail requirements 2/3.

## Torque budget (to be measured, not assumed)

- Measure the required torque on the real door **fully closed and
  latched** (packing pressure and frame contact raise the deadbolt
  friction): spring scale at the knob edge, force x radius, across
  the whole rotation including the stiffest point. An open-door or
  unlatched measurement underestimates.
- Derate the servo: the 10-12 kg cm figure is stall torque at 6 V.
  Plan on roughly half of stall as usable, expect clone variance,
  and evaluate at the loaded battery voltage near end of life -
  four AAs under a 1.5-2.5 A servo load sag hard, and the same sag
  can brown out the ESP32 (a separate supply path or local reservoir
  for the servo may be needed; the light side's power sheet has the
  same recording discipline).
- Design rule: usable torque at end-of-life voltage at least 2x the
  measured worst point. If unmet, the honest fallbacks are a
  higher-torque servo (re-opens the power budget and this study) or
  not proceeding. Changing the knob (option D) is not a fallback.
- Battery placeholder of 1.0 mAh per lock event covers a normal
  event only; stall/timeout events and pulse-discharge capacity
  loss in alkalines are extra and must be bounded by the timeout.

## Geometry unknowns (owner measurements, like U0 for the switch)

Before any CAD, in this order:

1. Thumb-turn type: plain, or anti-burglar (push-in, button,
   free-spinning, removable) - feasibility gate, see above.
2. Lock rotation direction (clockwise to lock?) and the knob's
   orientation when locked and unlocked (horizontal/vertical).
3. Photos front and side with a ruler; knob width, height, depth
   from the door face; the escutcheon (base plate) diameter, steps,
   and the flat area around it.
4. Clearances: distances to the door edge, frame, door guard, and a
   second lock if fitted; allowable unit depth so nothing hits the
   frame when the door closes.
5. Closed-door torque feel (light / medium / stiff) until a scale
   measurement exists; whether the outside key turns the thumb-turn
   with it.
6. Door face material and finish (paint, texture), whether magnets
   hold, and rental rules on adhesive mounting / reversibility.

## Failure-mode notes

- Finger/adapter slips mid-travel: the microswitch never triggers,
  the firmware times out and unpowers the servo; the door stays as
  it was. Acceptable, and the switch must sense the knob side so a
  slip cannot fake completion.
- Gear seizure or motor failure: with option E nothing is attached
  to the knob, so manual and key operation are unaffected. This is
  the decisive advantage over coupled options.
- Power stage fault (FET short, MCU hang): the firmware timeout
  assumes the MCU can cut power. A hardware watchdog or a one-shot
  power limit is a design item for the lock power stage if the
  project resumes; without it a fault could hold servo torque
  indefinitely.
- Power-on glitch: the servo rail is FET-gated and off by default,
  so an unsettled PWM line cannot drive the servo before the MCU
  configures it - keep that ordering in any revision.
- Mount shift from door slams: the mount must not be able to creep
  into the knob's rotation path; clearances all around, no tapered
  traps.

## Proposed next steps if resumed

1. Owner measurement set (above), about 10 minutes - item 1 first.
2. CAD option E for the measured knob, print after approval,
   bench-test on a spare lock or a knob mock: torque margin at
   end-of-life voltage, 20/20 lock cycles, manual and key operation
   with the unit fitted and unpowered.
3. Only then the door trial, with the acceptance criteria fixed
   before the trial, as with the light switch.
