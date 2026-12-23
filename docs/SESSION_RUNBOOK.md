# End-to-end bench session runbook

Single flow assembling the existing bench guides, runners, recorders, and
validators from first USB connection (Stage A / U2) through production restore,
Stage B wiring and U3, recorded U4–U6 sessions, evidence bundle checks, and the
start of battery operation.

- **Scope:** light-switch electronics and pusher (units U1–U6) through initial
  battery operation. The thumb-turn door lock (MG946R) side is on hold
  ([ROADMAP.md](../ROADMAP.md), [README.md](../README.md)).
- **Authority:** this runbook adds or changes no pass line, stop criterion,
  firmware constant, CAD dimension, or tool. Criteria remain in
  [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md),
  [BENCH_WIRING.md](BENCH_WIRING.md), [POWER_BUDGET.md](POWER_BUDGET.md),
  [U6_RECORD.md](U6_RECORD.md), [LIGHT_SWITCH.md](LIGHT_SWITCH.md),
  [ASSEMBLY.md](ASSEMBLY.md), and
  [cad/light_switch/PRINTING.md](../cad/light_switch/PRINTING.md).
- **Working rules (every step):**
  - Run commands from the repository root. Keep every `--run-dir` **outside**
    the checkout so `tools/preflight.py` sees a clean tree.
  - Close any serial monitor before uploading. Every upload via
    `tools/bench.sh` requires an explicit `PORT` and manually typing `UPLOAD`.
  - Never power the ESP32 from USB and an external pin supply (5 V/VIN/3V3) at
    the same time. Never feed the 9 g servo from ESP32 3.3 V, and never connect
    the external 5 V servo supply to ESP32 5V/VIN/3V3.
  - Rehearsal modes (`--dry-run` in Stage A/B runners, `--mode synthetic` in
    `tools/session_recorder.py`, `BENCH_DRY_RUN=1` in `tools/bench.sh`) use
    separate directories and never establish a physical result
    ([BENCH_TOOLS.md](BENCH_TOOLS.md)).

## Flow overview

| Step | Stage / Unit | Primary runner or tool | Ordering constraint |
|---|---|---|---|
| 1 | Stage A: first USB connection and U2 (includes U1 compile) | `python3 tools/stage_a_run.py --run-dir NEW` | First; USB-only, no servo or battery |
| 2 | Production restore (end of Stage A) | `stage_a_run.py` steps s4–s5 (or `--restore-only`) | Immediately after U2 (and after any U2 stop before proceeding) |
| 3 | Stage B wiring and remote photo review | [BENCH_WIRING.md](BENCH_WIRING.md) Section B, `tools/stage_b_checklist.py` | Only after U2 pass + production restore + remote review |
| 4 | U3: wake, alternating light servo, USB power cycle | `python3 tools/stage_b_run.py --run-dir NEW --u2-log FILE --restore-log FILE` | Only after Stage B wiring review and explicit `u3-go` |
| 5 | U4: deep-sleep current | `python3 -B tools/session_recorder.py --unit U4 --mode real --run-dir NEW` | U4, U5, U6 may run in any order once prerequisites hold |
| 6 | U5: battery ADC calibration | `python3 -B tools/session_recorder.py --unit U5 --mode real --run-dir NEW` | U4, U5, U6 may run in any order once prerequisites hold |
| 7 | U6: printed rig, direction, swing, force, 20/20 | `python3 -B tools/session_recorder.py --unit U6 --mode real --run-dir NEW` | Requires approved print set A + assembly; any order with U4/U5 |
| 8 | Evidence bundle assembly and cross-check | `tools/evidence_index.py`, `tools/u5_crosscheck.py`, `tools/evidence_hash.py` | After U2–U6 records are collected |
| 9 | Start of battery operation | [firmware/README.md](../firmware/README.md), [POWER_BUDGET.md](POWER_BUDGET.md), [ASSEMBLY.md](ASSEMBLY.md) §6, [LIGHT_SWITCH.md](LIGHT_SWITCH.md) | Only after U4–U6 review, tuned firmware flash, and wall trial (see [Gaps](#gaps)) |

---

## Step 1 · Stage A: first USB connection and U2 (with U1 compile)

### Entry conditions

- Clean repository checkout and working host toolchain: `arduino-cli`,
  `esp32:esp32` core (verified 4.0.0), and `ESP32Servo` (verified 3.2.1);
  installation steps are in [firmware/README.md](../firmware/README.md).
- Stage A hardware only ([BENCH_WIRING.md](BENCH_WIRING.md#a--connect-first-u2)):
  ESP32 board, USB data cable, and a jumper from GPIO35 directly to GND fitted
  while USB is unplugged. **No servo, no battery, no divider, no FET, no
  printed rig, no lock hardware.** Leave GPIO34 floating (ignore printed
  battery percentages).
- Both faces of the board and its markings photographed; board connected over
  USB; all other serial monitors closed.
- Interactive terminal (TTY) and a new `--run-dir` outside the checkout if
  using the Stage A runner.

### Tool or document to use

- Procedure and criteria: [BENCH_WIRING.md](BENCH_WIRING.md#a--connect-first-u2),
  [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md#u1---compile-about-15-min-no-hardware)
  (U1 and U2), and [STAGE_A_RUNNER.md](STAGE_A_RUNNER.md).
- **Guided runner (s0–s3, then continues into Step 2 for s4–s5):**
  ```sh
  python3 tools/stage_a_run.py --run-dir /path/outside/repo/stage-a-run
  ```
  - Runs `tools/stage_a_checklist.py` (which loads `tools/preflight.py`),
    `tools/bench.sh doctor`, `tools/bench.sh u1`, `tools/bench.sh u2 PORT`
    (temporary 60 s timer build; you retype the port and answer `UPLOAD`),
    bounded capture via `tools/serial_capture.py` (default 180 s), and
    `tools/bench_log.py u2`.
  - Rehearsal without flashing or monitoring: add `--dry-run` in a separate
    directory. Resume after pause/interruption: `--resume DIR`.
- **Standalone alternative:**
  ```sh
  python3 tools/preflight.py
  python3 tools/stage_a_checklist.py --confirm photo --confirm board --confirm gpio35-gnd --confirm no-servo --port PORT
  tools/bench.sh doctor
  tools/bench.sh u1
  # Optional extra U1 check (also runs host battery tests; needs g++):
  ./tools/build_check.sh
  tools/bench.sh ports
  tools/bench.sh u2 PORT
  python3 tools/serial_capture.py --port PORT --out u2-capture.txt --seconds 180
  python3 tools/bench_log.py u2 u2-capture.txt
  ```
  (Press the board's EN/reset button once after starting capture if the initial
  `[boot]` line was missed; hold BOOT if upload stalls at "Connecting...".)

### Exit evidence

- U1: `tools/bench.sh doctor` (`doctor: OK`) and `tools/bench.sh u1`
  (`U1: both sketches compile`), exit `0`; record `FQBN` if non-default and OS
  version.
- U2 serial log (`u2-capture-01.txt` or saved capture) from reset through the
  second `[timer]` wake and `[sleep]`, with `python3 tools/bench_log.py u2 FILE`
  exiting `0` (`COMPLETE`).
- Operator physical observations recorded: on-board LED blinked 1–3 times after
  boot; no heat, smell, buzzing, or motion; measured interval between two
  consecutive `[timer]` lines (~60 s).
- Photo of the board and Stage A wiring, plus board markings.
- Runner `journal.jsonl` and capture SHA-256 hashes if using `stage_a_run.py`.
- Note: `bench_log.py u2` exit `0` is serial evidence only; physical checks and
  photos remain operator attestations.

### What to do on a stop

- **Triggers:** preflight/doctor/u1 failure; missing or vanished port; no
  serial output; repeated `[boot]` without `[sleep]`; any `[lock]` line other
  than door-open skip; ROM reset or brownout (`bench_log.py u2` exit `3`);
  empty/missing capture or 3 incomplete attempts; board getting hot, unusual
  smell, buzzing, or motion.
- **Immediate action:** switch off any servo power (none should be attached),
  unplug USB, disconnect any external power, and report observations and saved
  logs ([STAGE_A_RUNNER.md](STAGE_A_RUNNER.md#stop-conditions)).
- **Pending 60 s build:** once `bench.sh u2` has started, the runner sets
  `restore_pending` and prints `BOARD MAY STILL CARRY THE 60 s BUILD` until
  Step 2 completes. Do **not** proceed to Stage B. After re-inspecting the
  bench and confirming no hardware hazard, run Step 2 (`--restore-only` or
  `tools/bench.sh flash-main PORT`).
- **Unknown upload (exit `1`):** do not repeat blindly. On resume,
  `stage_a_run.py` offers an observation capture or one explicit retry with
  `python3 tools/stage_a_run.py --resume DIR --allow-reupload s2` (requires a
  typed reason, fresh confirmations, retyped port, and typed `UPLOAD`).

---

## Step 2 · Production restore (end of Stage A)

### Entry conditions

- Step 1 U2 capture is complete, **or** recovering from a Step 1 stop or
  interruption after re-inspecting the bench and confirming no physical hazard.
- Same Stage A USB-only wiring (GPIO35 jumpered to GND, no servo, no external
  power); no other serial monitor open.

### Tool or document to use

- Procedure and criteria:
  [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md#analyze-a-saved-restore-log),
  [BENCH_WIRING.md](BENCH_WIRING.md#a--connect-first-u2), and
  [STAGE_A_RUNNER.md](STAGE_A_RUNNER.md#recovery).
- **Guided runner:** continues automatically as steps s4–s5 in
  `tools/stage_a_run.py` (`tools/bench.sh flash-main PORT`, bounded 30 s
  capture via `tools/serial_capture.py`, then `tools/restore_log.py`).
  - To recover production only after a STOP or in a separate run:
    ```sh
    python3 tools/stage_a_run.py --resume DIR --restore-only
    # or in a new directory outside the checkout:
    python3 tools/stage_a_run.py --run-dir /path/outside/repo/restore-run --restore-only
    ```
- **Standalone alternative:**
  ```sh
  tools/bench.sh flash-main PORT
  python3 tools/serial_capture.py --port PORT --out restore-capture.txt --seconds 30
  python3 tools/restore_log.py restore-capture.txt
  ```
- **Optional U2 + restore packet** (hand-written UTF-8 `meta.json` with
  `synthetic: false`, `commit`, `board`, `port`, `photo`, and
  `production_restore_log`; see [BENCH_TOOLS.md](BENCH_TOOLS.md)):
  ```sh
  python3 tools/u2_packet.py meta.json U2_LOG RESTORE_LOG
  ```

### Exit evidence

- Confirmed completion of `tools/bench.sh flash-main PORT` (exit `0`).
  `restore_log.py` cannot distinguish the 60 s build from the 6 h production
  build on `[boot]`/`[sleep]` alone, so confirming `flash-main` finished is
  mandatory.
- Saved restore capture (`restore-capture-01.txt` or saved log) analyzed by
  `python3 tools/restore_log.py FILE` exiting `0` (`[boot]` then `[sleep]`, no
  `[timer]`, no unexpected reset or `[lock]`).
- Physical observations recorded with no hazard; `stage_a_run.py` clears
  `restore_pending`, exits `0`, and prints the suggested `u2_packet.py` command
  with file hashes.
- Stage A evidence (U2 log, restore log, interval, board markings, photos, and
  optional `u2_packet.py` output) sent for remote review before Stage B.

### What to do on a stop

- **Triggers:** `restore_log.py` exit `3` (second `[boot]`, unexpected ROM
  reset or brownout, unexpected `[lock]`, deep-sleep wake banner, or a
  `[timer]` line suggesting the 60 s build is still loaded); 3 incomplete
  captures; unknown s4 upload (exit `1`); or physical hazard.
- **Immediate action:** unplug USB, disconnect any external power, treat the
  board as still carrying the 60 s build, and report. Do not rewire for Stage B
  until `flash-main` and a clean restore capture succeed.
- **Unknown s4 upload:** after re-inspecting, retry once explicitly with
  `python3 tools/stage_a_run.py --resume DIR --allow-reupload s4` (keeping
  `--restore-only` if the directory was started in restore-only mode).

---

## Step 3 · Stage B wiring and remote photo review

### Entry conditions

- Step 1 (U2) passed and Step 2 (production restore) verified, with saved
  regular files for both `U2_LOG` and `RESTORE_LOG`.
- Stage A remote review complete.
- Stage B parts on hand and identified ([BENCH_WIRING.md](BENCH_WIRING.md)):
  jumpers and breadboard, two 10 kOhm resistors, normally open momentary button
  (or safe insulated tap jumper), 9 g servo with **plain horn only** (no
  printed arm), and a separate regulated 5 V servo supply with confirmed model
  and current rating.
- **All power disconnected:** USB unplugged and external 5 V supply OFF and
  disconnected before changing any wire.

### Tool or document to use

- Wiring instructions and diagram:
  [BENCH_WIRING.md](BENCH_WIRING.md#b--only-after-u2-passes-and-production-boot-and-sleep-are-verified)
  (and [assets/bench-wiring.svg](assets/bench-wiring.svg)) plus the pin table
  in [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md).
- Read-only checklist preview (lists pending items when called with no flags,
  or verifies all nine operator confirmations):
  ```sh
  python3 tools/stage_b_checklist.py
  python3 tools/stage_b_checklist.py \
    --u2-pass --production-restored --power-off-rewiring \
    --resistors --button --servo-leads --common-ground \
    --external-5v-off --photo-review
  ```
  (`tools/stage_b_run.py` also invokes `stage_b_checklist.py` automatically
  during Step 4 after you type each confirmation.)

### Exit evidence

- Wiring completed with power off per [BENCH_WIRING.md](BENCH_WIRING.md):
  - Stage A GPIO35–GND jumper removed; 10 kOhm pull-down from GPIO35 to GND.
  - 10 kOhm pull-up from GPIO36 to ESP32 3.3 V.
  - Normally open button between GPIO33 and ESP32 3.3 V.
  - GPIO14 to 9 g servo signal; servo V+ **only** to the separate regulated 5 V
    output; servo, supply, and ESP32 grounds joined.
  - Plain horn only fitted; swing path clear of hands and cables.
- Wiring inspected for shorts and polarity and photographed.
- Remote photo review completed (reference recorded) **and** explicit
  instruction to start U3 received.
- USB may be reconnected for board power **with external 5 V servo power kept
  OFF** while waiting for Step 4.

### What to do on a stop

- **Triggers:** unclear board pin labels, servo lead functions, or supply
  suitability/current rating; suspected short or reversed polarity; any wire
  changed after the photo review.
- **Immediate action:** keep USB unplugged and external 5 V OFF; do not power
  the board or servo; send photos of both board faces/markings, servo label and
  connector, supply label, and wiring; obtain a new review before powering.

---

## Step 4 · U3: wake, alternating light servo, USB power cycle

### Entry conditions

- Step 3 complete: wiring finished, photographed, remotely reviewed, and
  explicit `u3-go` instruction received. If any wire changed after photo review,
  return to Step 3 first.
- Saved Stage A regular files (not symlinks): `U2_LOG` (passes
  `tools/bench_log.py u2` exit `0`) and `RESTORE_LOG` (passes
  `tools/restore_log.py` exit `0`).
- External 5 V servo supply is **OFF** at entry; plain horn fitted and swing
  path clear; all other serial monitors closed.
- Interactive terminal (TTY) and a new `--run-dir` outside the checkout if
  using `stage_b_run.py`.

### Tool or document to use

- Procedure and criteria:
  [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md#u3---wiring-wake-light-servo-about-30-min),
  [BENCH_WIRING.md](BENCH_WIRING.md#b--only-after-u2-passes-and-production-boot-and-sleep-are-verified),
  and [STAGE_B_RUNNER.md](STAGE_B_RUNNER.md).
- **Guided runner (steps b0–b11):**
  ```sh
  python3 tools/stage_b_run.py \
    --run-dir /path/outside/repo/stage-b-run \
    --u2-log /path/to/u2-capture-01.txt \
    --restore-log /path/to/restore-capture-01.txt
  ```
  - Checks `preflight.py`, `bench.sh doctor`, and both Stage A logs; gathers
    all typed gates (including `photo-review` + reference and `u3-go` +
    reference) and saves `stage-b-checklist-01.txt`; re-flashes production
    firmware via `tools/bench.sh flash-main PORT` (b4); captures servo-off
    `boot` (b5); gates `servo-power-on` (b6); runs taps `t1`–`t4` (b7, one
    attempt each); gates `servo-power-off`, USB power cycle, port retype, and
    `cycle` capture (b8); gates `servo-power-on` and `t5` (b9); builds and
    analyzes `u3-combined-01.txt` with `tools/bench_log.py u3` (b10); gates
    `servo-power-off` and `power-down` and records final notes (b11).
  - Rehearsal: add `--dry-run` in a separate directory. Resume: `--resume DIR`.
- **Standalone alternative:** run `tools/stage_b_checklist.py` with all nine
  flags, `tools/bench.sh flash-main PORT`, two `tools/serial_capture.py`
  captures split across the USB power cycle, combine copies safely into a new
  file without overwriting originals per
  [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md#analyze-a-saved-u2-or-u3-serial-log),
  and run `python3 tools/bench_log.py u3 u3-combined.txt`.
- **Optional U3 packet** (hand-written UTF-8 `meta.json` with `synthetic: false`,
  U2 metadata fields, `u2_record`, `stage_b_checklist`, `video`,
  `first_press_direction`, and `supply`; see [BENCH_TOOLS.md](BENCH_TOOLS.md)):
  ```sh
  python3 tools/u3_packet.py meta.json /path/to/u3-combined-01.txt
  ```

### Exit evidence

- `stage_b_run.py` exits `0` (or standalone `bench_log.py u3` exits `0` on the
  combined log): alternating `[light] ... 上側` and `下側` across four taps,
  clean USB power cycle (`[boot]` / `[sleep]`), and fifth tap returning to
  `上側`, with no unexpected `[lock]`, reset, or brownout.
- Saved `stage-b-checklist-01.txt`, all original segment captures and hashes,
  and `u3-combined-01.txt` (derived copy; originals kept untouched).
- Operator physical observations recorded: horn moved to centre (90 deg),
  swung ~12 deg, held ~0.3 s, and returned on each tap; no movement without a
  tap; first press direction viewed from the horn side (clockwise or
  anticlockwise); supply used; board marking; wiring photo; short video of two
  taps showing the horn.
- Shutdown gates confirmed (`servo-power-off`, then `power-down`).
- Note: `bench_log.py u3` exit `0` is serial evidence only; physical horn
  motion and power-cycle observation remain operator attestations.

### What to do on a stop

- **Triggers:** preflight/doctor or Stage A log failure; vanished port (outside
  the planned b8 replug); analyzer exit `3` on any segment or cumulative file
  (`[lock]`, repeated `[boot]`, ROM reset, brownout); 3 failed `boot`/`cycle`
  captures; any physical hazard (heat/smell, buzzing/binding/pushing against a
  stop, movement without a tap, press repeating after button release, ESP32
  reset during a press).
- **Immediate ordered shutdown** (especially when the runner prints
  `SERVO SUPPLY MAY STILL BE ON - SWITCH IT OFF`):
  1. Switch the external 5 V servo supply **OFF**.
  2. Unplug USB.
  3. Disconnect external power.
  4. Report observations and saved logs
     ([STAGE_B_RUNNER.md](STAGE_B_RUNNER.md#stop-conditions)).
- **Unfinished tap or unknown upload (exit `1`, not STOP):**
  - Tap segments (`t1`–`t5`) allow **one attempt only**. An empty, missing, or
    incomplete tap capture ends unfinished and goes straight to shutdown;
    `--resume DIR` never adds or repeats taps once taps have started. Start a
    fresh `--run-dir` with all gates re-confirmed.
  - For an unknown b4 upload only, retry once with
    `python3 tools/stage_b_run.py --resume DIR --allow-reupload b4` (typed
    reason, fresh gates, retyped port, typed `UPLOAD`).

---

## Steps 5–7 · Recorded U4, U5, and U6 sessions (`tools/session_recorder.py`)

Units U4, U5, and U6 are self-contained and may be run in **any order**,
subject to each unit's entry conditions
([EVIDENCE_INDEX.md](EVIDENCE_INDEX.md), [U4_U6_SESSIONS.md](U4_U6_SESSIONS.md)).

**Important boundary:** `tools/session_recorder.py` is strictly offline. It
guides prompts, enforces typed gates, copies attachments, writes journals and
records, and invokes only the offline packet/calculator tools
(`u4_packet.py`, `bench.sh u5-calc`, `u5_packet.py`, `u6_packet.py`). It never
opens a serial port, never flashes firmware, and never monitors serial output;
you run `tools/bench.sh` and `tools/serial_capture.py` yourself at the bench
and record the results in the session.

Common recorder commands (each unit uses its own new directory outside the
checkout; use `--mode synthetic` in a separate directory for rehearsals):

```sh
python3 -B tools/session_recorder.py --unit U4 --mode real --run-dir /path/outside/repo/u4-run
python3 -B tools/session_recorder.py --mode real --resume /path/outside/repo/u4-run
python3 -B tools/session_recorder.py --mode real --resume /path/outside/repo/u4-run --restore confirmed
```

Exit codes: `0` handoff ready, `1` unfinished/paused, `2` refused/invalid, `3`
stopped. Enter `/pause` to pause or `/stop` to stop collection at any prompt;
use `--restore pending|unknown|confirmed` to track production firmware
restoration separately, including after STOP.

---

## Step 5 · U4: deep-sleep current

### Entry conditions

- **Production firmware (6 h timer)** is flashed and `[boot]` ... `[sleep]` has
  been confirmed on USB only. If the board carries a temporary U2/U5/U6 build,
  flash `tools/bench.sh flash-main PORT` first (the 60 s build would wake
  inside the settle/observation window and corrupt steady readings).
- Multimeter with a current range resolving 0.01 mA (min/max or peak hold
  helpful for the optional timer-peak step) and a bench supply feeding the
  board through the meter (meter on a high current range or bypassed during
  startup).
- Input states per
  [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md#u4---deep-sleep-current-about-30-45-min):
  GPIO35 keeps its 10 kOhm pull-down to GND **and** is jumpered straight to
  GND; GPIO36 keeps its 10 kOhm pull-up to 3.3 V; GPIO33 and GPIO32 idle (no
  button pressed); lock side disconnected.
- **USB / pin-supply isolation:** quit the monitor and unplug USB before
  connecting the pin supply through the meter; switch off and physically
  disconnect the pin supply before ever reconnecting USB.
- Three configurations measured in order (change parts only with supply off):
  `(a)` board alone (divider, FET, servo removed); `(b)` divider restored on
  GPIO34; `(c)` GPIO27 FET + servo restored with servo's 5 V supply OFF (or
  explicitly recorded `"not built"` if the FET circuit is not built).
- New `--run-dir` outside the checkout.

### Tool or document to use

- Procedure and criteria:
  [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md#u4---deep-sleep-current-about-30-45-min),
  [POWER_BUDGET.md](POWER_BUDGET.md), and
  [U4_U6_SESSIONS.md](U4_U6_SESSIONS.md) (U4 section).
- **Bench commands (run manually at the bench):**
  ```sh
  # Before steady readings (USB only, pin supply disconnected):
  tools/bench.sh flash-main PORT
  tools/bench.sh monitor PORT
  # Optional timer peak ONLY AFTER all steady readings (last measured config only):
  tools/bench.sh u2 PORT
  tools/bench.sh monitor PORT
  # Mandatory restore after optional timer peak:
  tools/bench.sh flash-main PORT
  tools/bench.sh monitor PORT
  ```
- **Session recorder** (writes `record.json` and runs `tools/u4_packet.py`,
  which runs `tools/u4_current.py`):
  ```sh
  python3 -B tools/session_recorder.py --unit U4 --mode real --run-dir /path/outside/repo/u4-run
  python3 -B tools/session_recorder.py --mode real --resume /path/outside/repo/u4-run
  ```
- Standalone offline analysis: `python3 tools/u4_current.py record.json`,
  `python3 tools/u4_packet.py record.json`.

### Exit evidence

- Recorder exits `0` (`"state": "handoff ready"`), with committed `record.json`,
  copied photos for each measured configuration (`a`, `b`, and `c` if built),
  and saved `u4_packet.py` report (`u4_current.py` band preserved: `0` pass at
  <= 0.2 mA, `1` conditional at > 0.2 to 1.0 mA, `3` fail above 1.0 mA).
- Each measured configuration includes wiring description, supply path (pin
  plus any regulator or diode) and measured voltage, meter and range, steady
  reading or `[low, high]` range, five 1-minute readings after >= 1 min settle,
  and LED/LDO notes (or `unreadable`).
- Optional timer-peak entry recorded as `"skipped"`, `"not measurable"`, or
  measured peak mA + duration s on the last measured configuration (`c`, or `b`
  if `c` is `"not built"`), with `timer.flash_main_restored: true` confirmed if
  the 60 s build was flashed.

### What to do on a stop

- **Triggers:** any steady reading > 1.0 mA (automatically stops collection, or
  enter `/high VALUE`); unexpected wake (`[boot]`/`[timer]` or current burst ->
  `/wake`); blown meter fuse (`/fuse`); reading that never settles
  (`/unsettled`); or manual `/stop`.
- **Immediate action:** switch off and disconnect the supply; do **not** try to
  modify or fix the board; report preserved readings and photos.
- **If the optional 60 s build was already flashed:** switch off and disconnect
  the pin supply, connect USB, restore production firmware with
  `tools/bench.sh flash-main PORT`, confirm `[boot]`/`[sleep]`, unplug USB, and
  record `--restore confirmed` in the recorder.
- **On pause/interruption:** an interrupted 5-minute observation restarts at
  minute 1 on `--resume DIR`, with physical setup gates re-confirmed.

---

## Step 6 · U5: battery ADC calibration

### Entry conditions

- Actual divider resistors measured out of circuit with the multimeter
  (design values: R_TOP 120 kOhm, R_BOT 100 kOhm, ratio 2.20), then wired with
  R_TOP from adjustable supply+ to GPIO34 and R_BOT from GPIO34 to GND.
- Common GND shared between the adjustable supply and ESP32 **before**
  connecting the adjustable supply. ESP32 powered by USB; adjustable supply
  feeds the divider input only.
- Multimeter ready to read pack input voltage (divider top) and GPIO34 pin
  voltage (to GND) at all six points: **4.0, 4.5, 5.0, 5.5, 6.0, 6.6 V**.
- Wiring photographed; no other serial monitor open; new `--run-dir` outside
  the checkout.

### Tool or document to use

- Procedure and criteria:
  [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md#u5---battery-adc-calibration-about-30-45-min)
  and [U4_U6_SESSIONS.md](U4_U6_SESSIONS.md) (U5 section).
- **Bench commands (run manually at the bench):**
  ```sh
  # Round 1 (tracked ADC_CAL=1.00): press EN 3 times at each of the 6 voltages
  tools/bench.sh u5 PORT
  tools/bench.sh monitor PORT

  # Round 2 (candidate printed by u5-calc): remeasure ALL 6 voltages
  tools/bench.sh u5 PORT --cal <candidate>   # add --ratio <R> only if also testing DIVIDER_RATIO
  tools/bench.sh monitor PORT

  # Mandatory restore after Round 2 (or after any STOP):
  tools/bench.sh flash-main PORT
  tools/bench.sh monitor PORT
  ```
- **Session recorder** (saves `round1.csv` and `round2.csv`, runs
  `tools/bench.sh u5-calc` on both rounds, generates strict `u5-packet/1`
  `meta.json`, and runs `tools/u5_packet.py`):
  ```sh
  python3 -B tools/session_recorder.py --unit U5 --mode real --run-dir /path/outside/repo/u5-run
  python3 -B tools/session_recorder.py --mode real --resume /path/outside/repo/u5-run
  # After flash-main restore and boot/sleep check:
  python3 -B tools/session_recorder.py --mode real --resume /path/outside/repo/u5-run --restore confirmed
  ```
- Standalone offline tools: `tools/bench.sh u5-calc`,
  `python3 tools/u5_packet.py meta.json round1.csv round2.csv`.

### Exit evidence

- Recorder exits `0` (`"state": "handoff ready"`), with committed `round1.csv`,
  `round2.csv`, both `u5-calc` outputs and exit codes, `meta.json` (with
  measured `r_top_ohm` and `r_bot_ohm`, meter and supply models, both rounds'
  build constants, CSV SHA-256 pins, and wiring photo), copied wiring photo,
  saved `u5_packet.py` report, and confirmed production restore.
- Pass line (`tools/bench.sh u5-calc round2.csv --verify --cal <candidate>`):
  every remeasured point within `0.10 V` of meter (`RESULT: PASS`, exit `0`;
  `u5_packet.py` exit `0` prints a proposed constants diff without editing
  `firmware/door_lock.ino`). Round-1 errors never count; constants are updated
  by the PM, not during the bench session.

### What to do on a stop

- **Triggers:** GPIO34 pin voltage > 3.3 V (immediate stop before serial
  readings; `u5-calc` candidate exit `4` or verify exit `3`), no `[u5]` lines
  (enter `none` at a serial prompt), `RESULT: FAIL` in Round 2 (`u5-calc
  --verify` exit `3`), or manual `/stop`.
- **Immediate action:** switch off and disconnect the adjustable supply; if
  pin voltage exceeded 3.3 V, inspect the divider and supply before continuing.
  On `RESULT: FAIL`, report both tables and do **not** retry with different
  voltage points.
- **Mandatory restore:** flash production firmware with
  `tools/bench.sh flash-main PORT`, verify `[boot]`/`[sleep]`, and record
  `--restore confirmed` in the recorder (supported after STOP).
- **On pause/interruption:** resume repeats any incomplete point in full after
  re-confirming the same divider and build; if the setup cannot be confirmed,
  start a fresh `--run-dir`.

---

## Step 7 · U6: printed rig, direction, swing, force, 20/20

### Entry conditions

- **Before printing A1:** measure the 9 g servo with calipers and photograph it
  beside a ruler, then check against `wall_bracket.scad` nominals
  ([cad/light_switch/PRINTING.md](../cad/light_switch/PRINTING.md#before-printing-a1)):
  ```sh
  python3 tools/servo_dims.py --length MM --width MM --thickness MM --shaft-offset MM
  # Optional saved record packet:
  python3 tools/servo_packet.py record.json
  ```
  If any reading differs by more than ~1 mm (exit `3`), stop and report before
  printing A1. (Optional read-only CAD checks: `python3 tools/cad_manifest_check.py`,
  `python3 tools/cad_sensitivity.py`, `python3 tools/arm_sensitivity.py`.)
- Approved **print set A** (A1 wall bracket, A2 two-spoke arm, A3 dummy rocker
  box, A4 dummy rocker paddle) printed in order A2 -> A4 -> A3 -> A1 and
  post-print checks passed ([cad/light_switch/PRINTING.md](../cad/light_switch/PRINTING.md)).
  Print set B is **not** approved without a separate go-ahead.
- Bench rig assembled per [ASSEMBLY.md](ASSEMBLY.md) sections 1–4: dummy rocker
  assembled and tested by finger, wall bracket and dummy box fixed on bench
  board (shaft 37 mm from dummy face plane, pads over X = 10..21 mm right of
  centre), 2 mm felt fitted to both arm pads, horn seated with servo centred at
  rest (90 deg), hand-checked for rest clearance and no bracket contact.
- **Separate regulated 5 V servo supply** with common GND to ESP32 (USB alone
  can brown out; never power servo from ESP32 3.3 V or feed external 5 V to
  ESP32 5V/VIN/3V3); kitchen scale ready; hands and cables clear of the arm.
- New `--run-dir` outside the checkout.

### Tool or document to use

- Procedure and criteria:
  [cad/light_switch/PRINTING.md](../cad/light_switch/PRINTING.md),
  [ASSEMBLY.md](ASSEMBLY.md) (sections 1–5),
  [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md#u6---printed-rig-direction-swing-force-2020-assembly-about-30-min--measurement-about-30-min),
  [U6_RECORD.md](U6_RECORD.md), [LIGHT_SWITCH.md](LIGHT_SWITCH.md), and
  [U4_U6_SESSIONS.md](U4_U6_SESSIONS.md) (U6 section).
- **Bench commands (run manually at the bench):**
  ```sh
  # WARNING: tools/light_servo_bench AUTO-CYCLES every 4 s with NO pause command.
  # The only stop is removing servo power or USB. Keep hands and cables clear.
  tools/bench.sh u6 PORT
  tools/bench.sh monitor PORT   # serial keys: a/b single press, +/- swing 2 deg, r report
  # Capture a boot log during a press (optional helper, after closing other monitors):
  python3 tools/serial_capture.py --port PORT --out press-serial.txt --seconds 30

  # Mandatory restore after U6 (or after any STOP):
  tools/bench.sh flash-main PORT
  tools/bench.sh monitor PORT
  ```
- **Session recorder** (derives `upper_press_sign` from direction A, converts
  scale grams to newtons with `0.00981`, copies photos/video/press boot log,
  generates `record.json` and `meta.json`, and runs `tools/u6_packet.py` ->
  `tools/u6_record.py`):
  ```sh
  python3 -B tools/session_recorder.py --unit U6 --mode real --run-dir /path/outside/repo/u6-run
  python3 -B tools/session_recorder.py --mode real --resume /path/outside/repo/u6-run
  # After flash-main restore and boot/sleep check:
  python3 -B tools/session_recorder.py --mode real --resume /path/outside/repo/u6-run --restore confirmed
  ```
- Standalone offline tools: `python3 tools/u6_record.py record.json`,
  `python3 tools/u6_packet.py meta.json record.json`.

### Exit evidence

- Recorder exits `0` (`"state": "handoff ready"`), with committed `record.json`,
  `meta.json`, saved `u6_packet.py` report (`validator_exit` `0` for pass or
  `3` for recorded fail; exit `2` incomplete/invalid blocks handoff), and
  confirmed production restore (`flash-main`).
- Saved attachments copied into the run directory: rig, clearance, and scale
  photos; 20-cycle video; saved press boot log.
- Pass criteria ([U6_RECORD.md](U6_RECORD.md#validate-a-saved-record)): 20/20
  consecutive auto-cycle toggles on the dummy rocker, `0` double toggles,
  positive rest clearance on both sides, manual paddle travel OK with no pad
  drag at rest, and no ESP32 reset/brown-out. Tip force on the kitchen scale is
  descriptive only (do not tune toward the unreconciled legacy 5.5 N figure).
- On a passing record with a common whole-degree swing in 11–15 deg,
  `u6_record.py` proposes `LIGHT_PRESS_DELTA_DEG` and `LIGHT_UPPER_PRESS_SIGN`.

### What to do on a stop

- **Triggers:** pad touching bracket (`/contact`) or dragging at rest
  (`/drag`); arm hitting anything (`/binding`); servo stall or buzz (`/stall`,
  `/buzz`); servo or board getting hot (`/heat`); unexpected motion
  (`/motion`); or ESP32 reset/brown-out (`/reset`).
- **Immediate action:** **remove servo power immediately (then USB)**—the bench
  sketch has no pause command. Record the supply used and the press boot log
  (separates power brown-out from mechanics), record the stop in the recorder,
  and report.
- **Mandatory restore:** once safe, flash production firmware with
  `tools/bench.sh flash-main PORT`, confirm `[boot]`/`[sleep]`, and record
  `--restore confirmed` in the recorder.
- **On pause/interruption:** an interrupted 20-cycle trial restarts from 0 on
  resume.

---

## Step 8 · Evidence bundle assembly and cross-check (U2–U6)

### Entry conditions

- Saved real artifacts from Steps 1–7 (U2, U3, U4, U5, U6) exist in their run
  directories, with `synthetic: false` and no `SYNTHETIC` markers.
- A `bench-evidence-index/1` `index.json` has been authored pointing (by
  relative paths) to the saved artifacts for all units U2–U6
  ([EVIDENCE_INDEX.md](EVIDENCE_INDEX.md); see [Gap 1](#gaps)).

### Tool or document to use

- Reference: [EVIDENCE_INDEX.md](EVIDENCE_INDEX.md) and
  [BENCH_TOOLS.md](BENCH_TOOLS.md#evidence-checks).
- Commands:
  ```sh
  # Pin any unhashed artifacts into a new index copy (never overwrites):
  python3 tools/evidence_hash.py /path/to/index.json --out /path/to/index-pinned.json
  # Validate index structure, hashes, analyzers (U2/U3/U4/U6) and U5 bundle references:
  python3 tools/evidence_index.py /path/to/index-pinned.json --u5-meta /path/to/u5-meta.json
  # Cross-check U5 index status against u5_packet.py and u5-calc:
  python3 tools/u5_crosscheck.py /path/to/index-pinned.json /path/to/u5-meta.json
  ```

### Exit evidence

- `evidence_index.py` exits `0` (valid real index with every unit U2–U6
  recorded; read the reported statuses—exit `0` includes recorded fail or
  conditional outcomes, whereas exit `1` means unperformed/incomplete units).
- `u5_crosscheck.py` exits `0` (real U5 pass agrees with `u5_packet.py`).
- Human review completed for every item the index does **not** enforce:
  production restore logs (`restore_log.py` / `u2_packet.py`), photo and video
  contents, per-configuration U4 photos, U2 interval and board marking, U3
  first-press direction and supply, U5 resistor/instrument records, and U6
  press boot log contents ([EVIDENCE_INDEX.md](EVIDENCE_INDEX.md#not-enforced)).

### What to do on a stop

- **Triggers:** exit `2` (invalid schema, missing/symlinked/escaped file, hash
  mismatch, mislabelled photo/video extension, duplicate media bytes, U3
  timestamp earlier than U2, analyzer/status disagreement, or U5 metadata
  mismatch) or exit `4` (synthetic label/marker present in a real bundle).
- **Action:** do not edit original capture/record files or relabel synthetic
  files as real. Fix only the index reference/status error or collect missing
  real evidence in a fresh run, then re-run the checks.

---

## Step 9 · Start of battery operation (light-switch side)

Several links between completed U1–U6 bench units and unattended battery
operation are **not** yet covered by repository tools or procedures; see
[Gaps](#gaps) before attempting this step. What the existing documents define
is summarized here.

### Entry conditions

- U2–U6 real bench evidence reviewed and accepted (Step 8), including:
  - **U4 power-budget decision:** steady deep-sleep current meets the
    [POWER_BUDGET.md](POWER_BUDGET.md) pass line (<= 0.2 mA), or an explicit
    decision has been made on the conditional band (0.2–1.0 mA) / board power
    path ([ROADMAP.md](../ROADMAP.md) M1, [firmware/README.md](../firmware/README.md)).
  - **Firmware constants updated** in [firmware/door_lock.ino](../firmware/door_lock.ino)
    by the maintainer/PM from U5 (`ADC_CAL`, optional `DIVIDER_RATIO`), U6
    (`LIGHT_PRESS_DELTA_DEG`, `LIGHT_UPPER_PRESS_SIGN`), and the chosen pack
    (`BATTERY_TYPE`: AA x4 alkaline 6 V or NiMH x5), then compiled and checked
    (`tools/bench.sh u1`, `./tools/build_check.sh`,
    `python3 tools/test_firmware_safety.py`, `python3 tools/doc_consistency.py`)
    and flashed with `tools/bench.sh flash-main PORT`.
  - **Wall trial passed** ([ASSEMBLY.md](ASSEMBLY.md) §6,
    [LIGHT_SWITCH.md](LIGHT_SWITCH.md)): bracket mounted beside the real wall
    switch (right side) with re-peelable adhesive strips (tested on an
    inconspicuous area first); 20/20 consecutive toggles on the real rocker;
    manual operation at rest with normal effort and full travel; no double
    toggles; trace-free removal verified.
  - **Battery-mode hardware wired and checked with power off**
    ([firmware/README.md](../firmware/README.md),
    [firmware/door_lock.ino](../firmware/door_lock.ino),
    [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md)):
    - Battery pack (AA x4 alkaline 6 V or NiMH x5) with voltage divider
      (`R_TOP`/`R_BOT` -> GPIO34).
    - FET-gated servo power rail on GPIO27 (`SERVO_POWER_ACTIVE_HIGH` matching
      circuit polarity, bulk capacitor on servo rail, verified 0 V on servo
      rail in deep sleep so manual operation stays free).
    - While the thumb-turn lock side stays on hold: GPIO35 pulled LOW to GND
      via external 10 kOhm resistor (door reads open so `runLockSequence()`
      never runs), GPIO36 pulled HIGH to 3.3 V via external 10 kOhm resistor,
      light button on GPIO33 to 3.3 V.
    - USB disconnected before applying battery power.

### Tool or document to use

- [firmware/README.md](../firmware/README.md) ("配線の考え方", "パラメータ調整手順",
  "実機で最初に確認すべきこと", and "Static safety audit (#103)").
- [firmware/door_lock.ino](../firmware/door_lock.ino) and
  [firmware/battery_estimator.h](../firmware/battery_estimator.h).
- [POWER_BUDGET.md](POWER_BUDGET.md), [ASSEMBLY.md](ASSEMBLY.md) §6,
  [LIGHT_SWITCH.md](LIGHT_SWITCH.md), and [ROADMAP.md](../ROADMAP.md) (M2–M3).
- Build/flash commands: `tools/bench.sh u1`, `./tools/build_check.sh`,
  `tools/bench.sh flash-main PORT` (while on USB only, battery disconnected).

### Exit evidence

- Production firmware with tuned U5/U6 constants flashed and verified before
  disconnecting USB.
- Wall-trial acceptance criteria met ([LIGHT_SWITCH.md](LIGHT_SWITCH.md)) and
  [POWER_BUDGET.md](POWER_BUDGET.md) lifetime estimate updated from U4 + U6.
- On battery power-up: status LED on GPIO2 blinks the expected initial battery
  level (1 = OK >= 40%, 2 = Low >= 15%, 3 = Replace < 15%) and returns to deep
  sleep; servo rail measures 0 V in deep sleep; a short tap of GPIO33 toggles
  the light (first press after power loss is upper per
  [LIGHT_SWITCH.md](LIGHT_SWITCH.md)) and returns to rest clear of the rocker
  with normal manual switch feel.
- If notify-only WiFi low-battery alerts are enabled (`WIFI_NOTIFY_ENABLED`,
  `WIFI_SSID`, `WIFI_PASSWORD`, `https://` `NOTIFY_URL`), verified with a
  forced-low test while confirming no receive/unlock path exists
  ([ROADMAP.md](../ROADMAP.md) M2, [firmware/README.md](../firmware/README.md)).

### What to do on a stop

- **Triggers:** servo rail remains energized during sleep (FET polarity or
  fault), arm contacts/drags rocker at rest or impedes manual switch operation,
  ESP32 browns out or resets during a press, light button sticks HIGH causing
  repeated alternating wakes (known limitation #117 in
  [firmware/README.md](../firmware/README.md)), unexpected heat/smell/buzzing,
  or wallpaper/adhesive damage during wall trial.
- **Immediate action:** disconnect the battery pack immediately (never leave an
  unattended faulted rig on the wall or on battery), confirm the wall rocker
  operates freely by hand, remove the wall unit if mechanics are in doubt, and
  record observations before reconnecting USB to diagnose.

---

## Gaps

Where the existing repository pieces do **not** connect cleanly, no invented
step or tool has been added. The gaps below remain open:

1. **Manual bridge from Stage A/B runners and U4–U6 recorders to packet metadata
   and `evidence_index.py`:**
   - `tools/stage_a_run.py` and `tools/stage_b_run.py` print suggested
     `u2_packet.py` / `u3_packet.py` commands, but do not write `meta.json` or
     invoke the packet tools ([STAGE_A_RUNNER.md](STAGE_A_RUNNER.md),
     [STAGE_B_RUNNER.md](STAGE_B_RUNNER.md)).
   - Nothing automatically combines the separate Stage A, Stage B, U4, U5, and
     U6 run directories into a `bench-evidence-index/1` `index.json`.
   - `tools/evidence_index.py` does not invoke `tools/restore_log.py`, does not
     verify that production firmware was restored after U2, U4 (optional timer
     step), U5, or U6, and does not audit non-file "Send back" items
     ([EVIDENCE_INDEX.md](EVIDENCE_INDEX.md#limitations)).

2. **No guided upload/capture runner for U4, U5, or U6:**
   - Unlike `stage_a_run.py` and `stage_b_run.py`, `tools/session_recorder.py`
     is offline-only: it never runs `tools/bench.sh` uploads (`flash-main`,
     `u2`, `u5`, `u6`), never runs `tools/serial_capture.py` (for example for
     the U6 press boot log or post-unit restore logs), and cannot run
     `tools/restore_log.py` to back its `--restore confirmed` attestation
     ([U4_U6_SESSIONS.md](U4_U6_SESSIONS.md)).

3. **No schematic, BOM, or bench verification unit for the FET servo-power rail
   or the ESP32 battery power path:**
   - [firmware/README.md](../firmware/README.md) notes that powering the ESP32
     from battery without a high-quiescent dev-board regulator must be designed
     separately, and describes the GPIO27 MOSFET + bulk-capacitor rail only at
     block level; [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md) allows U4
     configuration `(c)` to be `"not built"`.
   - There is no schematic, selected MOSFET/regulator BOM, wiring guide, or
     bench unit that verifies FET polarity, 0 V servo rail during sleep, or
     loaded battery brown-out margin on AA x4 / NiMH x5 packs.

4. **No post-tuning verification step between applying U5/U6 constants and
   deploying to the wall/battery:**
   - `u5_packet.py` and `u6_record.py` print proposed constant changes, and
     [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md) assigns editing
     `firmware/door_lock.ino` to the PM.
   - There is no documented bench check or runner for re-verifying the
     **tuned production firmware** (using GPIO33 button taps rather than
     `tools/light_servo_bench`) on the dummy rig, including the three
     open-loop state checks in [LIGHT_SWITCH.md](LIGHT_SWITCH.md).

5. **No wall-trial runbook, record sheet, validator, or evidence-index slot:**
   - [ASSEMBLY.md](ASSEMBLY.md) §6 and [LIGHT_SWITCH.md](LIGHT_SWITCH.md) state
     the wall-trial acceptance criteria, but no session runner, record format,
     validator, or evidence-index entry exists for the wall trial.

6. **No enclosure/cable design or battery-operation startup checklist:**
   - [LIGHT_SWITCH.md](LIGHT_SWITCH.md) places the ESP32 and battery box in a
     separate case connected by a cable to the wall bracket, but `cad/` only
     contains `cad/light_switch/` parts for the bracket, arm, and dummy rocker
     (no enclosure or cable-routing design).
   - No battery-startup checklist exists for confirming `BATTERY_TYPE` and
     `DEBUG_SERIAL` before deployment, confirming idle pulls on GPIO35/GPIO36,
     or handling the battery-replacement reset gesture (holding GPIO32 HIGH for
     > 5 s in [firmware/door_lock.ino](../firmware/door_lock.ino)) when GPIO32
     has no button fitted in a light-switch-only build.

7. **No procedure or tooling for the forced-low WiFi notification test or M3
   field battery logging:**
   - [ROADMAP.md](../ROADMAP.md) (M2 and M3) and
     [firmware/README.md](../firmware/README.md) call for a forced-low test of
     notify-only WiFi alerts and for logging pack voltage over real battery
     life to fit [firmware/battery_estimator.h](../firmware/battery_estimator.h)
     and [POWER_BUDGET.md](POWER_BUDGET.md) event costs, but no test procedure,
     logging mechanism (when off USB), or record format exists yet.

8. **Held light-button wake-loop limitation (#117) is unresolved:**
   - [firmware/README.md](../firmware/README.md) documents that GPIO33 is not
     debounced or waited on for release, so a stuck or held button wakes the
     board continuously and drains the battery; a fix is intentionally deferred
     until bench wake evidence is collected.
