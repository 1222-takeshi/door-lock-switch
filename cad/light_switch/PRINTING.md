# Printing manifest - light-switch pusher (design v1)

Status: **set A approved for printing** (owner, 2026-12-12), Flashforge
Adventurer 3 with FlashPrint, ordinary PLA 1.75 mm. Set B is optional and
**not approved** in this package. Printing itself and all bench work remain
owner actions. All models are render-verified in OpenSCAD 2021.01 as single
valid solids; sizes below are the checked bounding boxes
(`tools/cad_expected.json`).

Filament and time figures are estimates computed from the mesh volumes
(PLA, 3 walls, 30% infill, 0.2 mm layers, Adventurer 3 at an effective
~7 mm3/s; real times vary roughly +/-40% with slicer settings). The
settings below follow that assumption; they were not test-printed, so
treat the first part as the calibration print.

## Print set A - bench tuning (U6) for design v1

The STL files are exported from the SCAD files in the frame described in
each SCAD header (X right, Y out from the wall, Z up) and are kept outside
the repository: `wall_bracket.stl`, `arm_two_spoke.stl`,
`dummy_rocker_box.stl`, `dummy_rocker_paddle.stl`. The wall bracket doubles
as the rig mount (its adhesive pad has screw holes for the bench board) and
the dummy rocker stands in for the real switch.

| # | Part | Source (part=) | Model size X x Y x Z (mm) | Filament | Time |
|---|---|---|---|---|---|
| A1 | Wall bracket | `wall_bracket.scad` (`bracket`) | 75 x 60 x 80 | ~24 g | ~1.2 h |
| A2 | Two-spoke arm | `arm_two_spoke.scad` | 10 x 34.4 x 46.8 | ~3 g | ~0.2 h |
| A3 | Dummy rocker box | `dummy_rocker.scad` (`box`) | 79 x 26 x 124 | ~35 g | ~1.8 h |
| A4 | Dummy rocker paddle | `dummy_rocker.scad` (`paddle`) | 46 x 4 x 92 | ~12 g | ~0.6 h |

Set A total: about 74 g, about 3.8 h (support material for A1 not included
in the weight).

### Common settings (all four parts)

| Setting | Value |
|---|---|
| Printer / slicer | Flashforge Adventurer 3, FlashPrint |
| Material | PLA, 1.75 mm, ordinary (not "silk", wood or carbon-filled) |
| Nozzle | 0.4 mm (as shipped; confirm the size marked on the nozzle) |
| Nozzle / bed temperature | 210 C / 50 C. If the filament label gives a different PLA range, stay inside it. If the first layer will not stick, raise the bed to 55-60 C before touching anything else |
| Scale | 100% (check the size panel against the table; no auto-scaling) |
| Layer height | 0.2 mm |
| Shells (walls) | 3 |
| Top / bottom layers | 4 / 4 (0.8 mm) |
| Infill | 30%, pattern set explicitly to hexagon (do not rely on the default) |
| Speeds | First layer about 20 mm/s; shells about 40 mm/s; infill and travel at the FlashPrint PLA defaults (about 60 and 80 mm/s). Field names differ between FlashPrint versions; if a separate first-layer speed is not offered, keep the default |
| Raft | Never (it would spoil the flat mating faces) |
| Cooling fan | FlashPrint default for PLA |

FlashPrint's rotation sign convention is not verified here. For every
rotation below, the **face-down visual check** decides: if the check fails,
use the opposite sign.

### Part-specific settings and orientation

Frame reminder: in the SCAD files Z is up and Y points out from the wall.
"Rotate X +90" means the model's Y axis ends up pointing up.

| Part | Rotation | Face down on the bed | Supports | Brim | Footprint on bed x height (mm) |
|---|---|---|---|---|---|
| A1 | X +90 | Pad back (model Y = 0 face) | Yes (see below) | 3 mm | 75 x 80, 60 tall |
| A2 | Y +90 | Servo-side (+X) face | No | Off | 46.8 x 34.4, 10 tall |
| A3 | X +90 | Back flange (model Y = 0 face) | No | 3 mm | 79 x 124, 26 tall |
| A4 | X -90 | Front (+Y) face, the face the arm pads press | No | Off | 46 x 92, 4 tall |

All footprints and heights fit the 150 x 150 x 150 mm build volume, brims
included (largest: A3, about 85 x 130 mm).

**A1 wall bracket - pad back down.** The pad is the 60 x 80 x 3 mm plate at
model Y 0..3. Rotating so the model's Y axis points up puts the pad on the
bed and the shelf, servo base and end cheek stand above it as vertical
walls.
- Face-down check: the face on the bed is a plain 60 x 80 mm rectangle with
  four 3.2 mm holes, each 6 mm in from a corner. The shelf (75 mm wide,
  3 mm thick) stands upright above it, offset to the left of the pad (the pad
  covers only the right 60 mm of the 75), with the servo base and end cheek
  on its face; the bracket is 60 mm tall.
- Supports are needed: the shelf starts at model Y = 7, so its lower edge
  (X 23..58 and between the posts) hangs above the bed, and the servo base
  (starts at Y = 26) and the 3 mm end cheek (starts at Y = 26, about 18 mm
  wide) overhang further up. Most of this support would stand on the pad
  top, not on the bed, so use a support mode that allows supports on the
  model ("everywhere"), not "touching the build plate only". Preview the
  layers and confirm there is support under the shelf's lower edge and under
  the cheek. The gussets under the two posts slope at about 45 deg: check in
  the preview whether FlashPrint supports them; if it does not, a small
  sag there is cosmetic.
- The four zip-tie slots (about 4 x 3 mm each) must stay open; check
  the preview that support does not fill them solid, and clear them after
  printing if it does.
- The servo-dependent dimensions (body 22.4 x 22.2 x 11.8 mm, shaft offset
  5.2 mm from the body centre) are nominal SG90 values; the exact servo model
  is not recorded. See "Before printing A1".

**A2 two-spoke arm - servo-side (+X) face down.** The pads protrude from the
hub toward the rocker (model X from -8 to +2) and are flush with the hub's
+X face (X = +2), so that +X face is the only plane that touches all of
hub, spokes and pads. Printing it face down needs no support; printing it
the other way round would leave the hub and spokes 6 mm in the air. (The
older wording "flat on the rocker-side face" and the comment in
`arm_two_spoke.scad` say "-X face"; the coordinates in the SCAD file show the
flat face is +X.)
- Face-down check: the bed face is flat across the hub and both disc pads;
  it shows the large round recess (21 mm diameter, with a smaller 13 mm
  step) in the hub. The two 10 mm pad discs and the spokes stand 4 mm above
  the face, the pad discs rising to 10 mm. The recess is bridged over the
  bed: the 21 mm step hangs off a rim only about 0.5 mm wide (hub radius
  11 mm, recess radius 10.5 mm), so it prints as a short bridge. Some sag or
  roughness is possible; this is a visual/model check, and the post-print
  test is that the horn seats flat.
- The pad faces (top, rocker side) take the felt later.

**A3 dummy rocker box - flange down, opening up.** "As modelled" (Z up)
would stand the 124 mm flange on its edge, so the model must be rotated:
the 79 x 124 mm back flange at model Y 0..2.5 goes on the bed and the side
walls and stops rise 26 mm.
- Face-down check: the bed face is a plain 79 x 124 mm rectangle with four
  holes near the corners; looking from above you see a shallow open box
  (opening up) with two tilt stops inside near the top and bottom ends, the
  spring post in the middle and an M3 pivot hole through each side wall at
  the middle.
- Largest and longest part; the lightening pockets are on the paddle, not
  the box. Use the brim to hold the long 2.5 mm flange edges down.

**A4 dummy rocker paddle - front face down.** "As modelled" would stand
the 92 mm paddle on a 4 mm edge, so the model must be laid flat. The back
(-Y) face carries the 2 mm-deep spring pocket and two lightening pockets;
keep these facing up so they print open (face-down they would be bridged
voids). The front (+Y) face, which the arm pads press, is the smooth bed
face.
- Face-down check: from above the pockets are visible (three round pockets:
  one 6.4 mm spring pocket on the centre line below the middle, two 16 mm
  lightening pockets on the same side of the width, one above and one below
  the middle); from below the face is plain.
- The M3 pivot hole runs through the 4 mm thickness along the width and
  leaves only about 0.4 mm of wall above and below; handle gently.
- Needs an M3 screw (pivot) and a pen-class compression spring at assembly
  time (not printed parts).

### Print order

1. **A2** (about 0.2 h): fastest test of first-layer adhesion, temperature
   and scale. Check the horn fits (below).
2. **A4** (about 0.6 h): check the M3 hole and pocket orientation.
3. **A3** (about 1.8 h).
4. **A1** (about 1.2 h, plus support removal): last, because it depends on the
   exact servo ("Before printing A1").

Stop and report if any part shows the failures listed under "Stop" below.

### Before printing A1

The exact servo model is not recorded, and A1 is the only part tied to the
servo body. Measure the 9 g servo with calipers (body length along the
shaft axis, body width, body thickness, distance from the shaft centre to
the body centre) and photograph it beside a ruler. The SCAD defaults are
22.4 x 22.2 x 11.8 mm with a shaft offset of 5.2 mm (the file says "confirm").
If any measurement differs by more than about 1 mm, report the numbers
before printing A1 instead of printing it. This is a visual/model check;
no threshold is defined elsewhere in the repository.

To compare the readings with the SCAD nominals (read from `wall_bracket.scad`)
and see the proposed parameter diff (nothing is edited), run
`python3 tools/servo_dims.py --length L --width W --thickness T --shaft-offset S`
(mm). It exits 3 with WARN above that 1 mm boundary; it is not an
acceptance criterion.

### Quick post-print checks

These are sanity checks, not acceptance criteria.

- Size: measure each part against the table; within about 0.5 mm is normal
  for an FDM print (the CAD check itself is +/-0.15 mm on the exported
  model, not on the print).
- A1: pad back flat on a table with no rocking; the four pad holes are
  open; the servo drops into the cradle without forcing and the zip-tie
  slots are open; supports removed cleanly from the shelf underside.
- A2: horn and shaft boss seat flat in the hub recess; the centre hole
  passes the horn screw; the pads are flat for the felt.
- A3: the flange sits flat without lifted corners; the paddle's M3 screw
  passes through both side-wall holes.
- A4: the M3 screw passes through the paddle hole without forcing (ream
  gently with a 3 mm drill by hand if tight); the paddle, in the box, swings
  to both stops by hand.
- A3 + A4 together: both halves press in about 3 mm at the ends and the
  spring returns the paddle (`docs/ASSEMBLY.md` section 1).

### Stop

Stop printing and report, with a photo, if: a part will not stick or
detaches during printing; the nozzle drags or strings heavily; the first
layer is not continuous; supports fuse so that the shelf underside or the
tie slots cannot be cleaned; any part exceeds the table by more than about
1 mm. Do not retry endlessly: one adjusted attempt (bed 55-60 C, or a
cleaner bed) then report.

## Print set B - optional, NOT approved in this package

The v0 rig parts, only needed if the tip force is measured with the
single-spoke arm before the v1 tuning (the design doc's force margin is
about 2x, so this set can be skipped unless U6 shows a shortfall). Do not
print without a separate go-ahead; orientation and supports for these are
not specified here.

| # | Part | Source | Size (mm) | Filament | Time |
|---|---|---|---|---|---|
| B1 | Rig bracket | `bracket.scad` | 60 x 40 x 80 | ~17 g | ~0.9 h |
| B2 | Rig pusher arm | `pusher_arm.scad` | 36 x 14 x 4 | ~1 g | ~0.1 h |

Set B total: about 18 g, about 1.0 h.

## After printing

1. Assemble the dummy rocker (paddle + M3 pivot + spring) and screw
   the wall bracket and dummy box to the bench board at the rocker
   spacing of the design (rocker centre = bracket shaft height).
2. Run the bench units in `docs/BENCH_QUICKSTART.md`; U6 uses
   `tools/light_servo_bench/` (design v1 version): tune the press swing
   for 20/20 toggles on the dummy, measure tip force on a kitchen scale,
   confirm rest clearance.
3. Only after U6 passes: wall trial per `docs/LIGHT_SWITCH.md`
   acceptance criteria.
