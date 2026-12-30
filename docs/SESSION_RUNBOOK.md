# End-to-end bench session runbook

Single flow assembling the existing bench guides, runners, recorders, and
validators from first USB connection (Stage A / U2) through production restore,
Stage B wiring and U3, recorded U4–U6 sessions, evidence bundle checks, and the
handoff to the wall trial and battery operation.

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
    ([BENCH_TOOLS.md](BENCH_TOOLS.md)). Resume a runner rehearsal with
    `--dry-run`. A standalone `serial_capture.py` still opens the port
    when `BENCH_DRY_RUN=1` is set.

## Flow overview

| Step | Stage / Unit | Primary runner or tool | Ordering constraint |
|---|---|---|---|
| 1 | Stage A: first USB connection and U2 (includes U1 compile) | `python3 tools/stage_a_run.py --run-dir NEW` | First; USB-only, no servo or battery |
| 2 | Production restore (end of Stage A) | `stage_a_run.py` steps s4–s5 (or `--restore-only`) | Immediately after U2 (and after any U2 stop before proceeding) |
| 3 | Stage B wiring and remote photo review | [BENCH_WIRING.md](BENCH_WIRING.md) Section B, `tools/stage_b_checklist.py` | Wire after U2 passes and production restore is verified. Submit the new wiring photo for review. |
| 4 | U3: wake, alternating light servo, USB power cycle | `python3 tools/stage_b_run.py --run-dir NEW --u2-log FILE --restore-log FILE` | Only after Stage B wiring review and explicit `u3-go` |
| 5 | U4: deep-sleep current | `python3 -B tools/session_recorder.py --unit U4 --mode real --run-dir NEW` | U4, U5, U6 may run in any order once prerequisites hold |
| 6 | U5: battery ADC calibration | `python3 -B tools/session_recorder.py --unit U5 --mode real --run-dir NEW` | U4, U5, U6 may run in any order once prerequisites hold |
| 7 | U6: printed rig, direction, swing, force, 20/20 | `python3 -B tools/session_recorder.py --unit U6 --mode real --run-dir NEW` | Requires approved print set A + assembly; any order with U4/U5 |
| 8 | Evidence bundle assembly and cross-check | `tools/evidence_index.py`, `tools/u5_crosscheck.py`, `tools/evidence_hash.py` | After U2–U6 records are collected |
| 9 | Wall trial and battery-operation handoff | [firmware/README.md](../firmware/README.md), [POWER_BUDGET.md](POWER_BUDGET.md), [ASSEMBLY.md](ASSEMBLY.md) §6, [LIGHT_SWITCH.md](LIGHT_SWITCH.md) | U6 must pass before the wall trial. See [Gaps](#gaps) for the battery-operation handoff. |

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
- Both faces of the board and its markings photographed. Identify the board
  and verify the port with the remote operator per the wiring guide. Connect
  the board over USB and close all other serial monitors.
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
  python3 tools/serial_capture.py --port PORT --out u2-capture.txt --seconds 180 --reset
  python3 tools/bench_log.py u2 u2-capture.txt
  ```
  (Press the board's EN/reset button once after starting capture if the tool
  reports that auto-reset failed. If asked by the remote operator, hold BOOT when an
  upload stalls at "Connecting..." until the upload starts.)

### Stage A readiness results

- #496: the [Stage A runner](STAGE_A_RUNNER.md) and the bench helper were exercised against the current firmware behaviour with no mismatch found, and the full `tools/test_*.py` suite passed; this is host-side verification only and does not replace the real U2 capture or any operator observation.
- [Firmware log contract checks (#497)](../tools/test_log_contract.py) records that host-side checks (`tools/test_log_contract.py`) pin the firmware boot banner, sleep line, and door-open timer-wake lines, so a firmware change to those lines fails on the host before it can break a real session observation.

### Exit evidence

- U1: `tools/bench.sh doctor` (`doctor: OK`) and `tools/bench.sh u1`
  (`U1: both sketches compile`), exit `0`. Save both full outputs, the OS
  version and the `FQBN` if non-default.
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
  than door-open skip; unexpected ROM reset or brownout (`bench_log.py u2`
  exit `3`); a capture, child-process or integrity STOP listed in the Stage A
  runner guide; or board getting hot, unusual smell, buzzing, or motion.
- **Immediate action:** switch off any servo power (none should be attached),
  unplug USB, disconnect any external power, and report observations and saved
  logs ([STAGE_A_RUNNER.md](STAGE_A_RUNNER.md#stop-conditions)).
- **Pending 60 s build:** once `bench.sh u2` has started, the runner sets
  `restore_pending` and prints `BOARD MAY STILL CARRY THE 60 s BUILD` until
  Step 2 completes. Do **not** proceed to Stage B. After re-inspecting the
  bench and confirming no hardware hazard, run Step 2 (`--restore-only` or
  `tools/bench.sh flash-main PORT`).
- **Unknown upload (exit `1`):** follow the same shutdown and report. On resume,
  `stage_a_run.py` offers an observation capture or one explicit retry with
  `python3 tools/stage_a_run.py --resume DIR --allow-reupload s2` (requires a
  typed reason, fresh confirmations, retyped port, and typed `UPLOAD`).
  Even a complete observation capture leaves the upload outcome unknown.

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
  python3 tools/serial_capture.py --port PORT --out restore-capture.txt --seconds 30 --reset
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
- Physical observations recorded with no hazard. A successful real Stage A
  run clears `restore_pending` and exits `0`. The runner lists capture hashes
  and suggests the `u2_packet.py` command only for a completed full real run.
  Stage B still requires saved evidence of a U2 pass after a restore-only run.
- Stage A evidence (U2 log, restore log, interval, board markings, photos, and
  optional `u2_packet.py` output) sent for remote review before Stage B.

### What to do on a stop

- **Triggers:** `restore_log.py` exit `3` (second `[boot]`, unexpected ROM
  reset or brownout, unexpected `[lock]`, deep-sleep wake banner, or a
  `[timer]` line suggesting the 60 s build is still loaded); a Stage A capture,
  child-process or integrity STOP; unknown s4 upload (exit `1`); or physical
  hazard.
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
- After inspection and photography, reconnect USB for board power with
  **external 5 V servo power OFF** while waiting for remote review and U3
  instructions.

### What to do on a stop

- **Triggers:** unclear board pin labels, servo lead functions, or supply
  suitability/current rating; suspected short or reversed polarity; any wire
  changed after the photo review.
- **Immediate action:** keep USB unplugged and external 5 V OFF; do not power
  the board or servo while identification, shorts or polarity are in doubt.
  Send the board, servo, supply and wiring photos for review. If wires changed
  after review, re-inspect and photograph the wiring, get a new review and
  start a new Stage B run.

---

## Step 4 · U3: wake, alternating light servo, USB power cycle

### Entry conditions

- Step 3 complete: wiring finished, photographed, remotely reviewed, and
  explicit instruction to start U3 received. The runner records that
  instruction at the `u3-go` gate. If any wire changed after photo review,
  return to Step 3 and use a new run directory.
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
    `boot` and checks it with `tools/restore_log.py` (b5); gates
    `servo-power-on` (b6); runs taps `t1`–`t4` (b7, one attempt each);
    gates `servo-power-off`, USB power cycle, and port retype, then captures
    `cycle` and checks it with `tools/restore_log.py` (b8); gates
    `servo-power-on` and captures `t5` (b9); builds and
    analyzes `u3-combined-01.txt` with `tools/bench_log.py u3` (b10); gates
    `servo-power-off` and `power-down` and records final notes (b11).
  - Rehearsal: add `--dry-run` in a separate directory. Resume: `--resume DIR`.
- **Standalone alternative:** after review and explicit instructions, run
  the Stage B checklist, save its output, and follow the U3 quickstart.
  Flash production with `tools/bench.sh flash-main PORT`. Tap GPIO33 for
  under a second and wait for `[sleep]` between taps. Do four taps, power-cycle
  the board over USB, then tap once more. Split the `tools/serial_capture.py` captures
  at the USB cycle. Use `--reset` when opening the post-cycle capture and
  retain its `[boot]` and `[sleep]`. Combine
  copies in a new file as described in
  [BENCH_QUICKSTART.md](BENCH_QUICKSTART.md#analyze-a-saved-u2-or-u3-serial-log),
  then run `python3 tools/bench_log.py u3 u3-combined.txt`.
- **Optional U3 packet.** Write a UTF-8 `meta.json` with `synthetic: false`,
  `commit`, `board`, `port`, `u2_record`, `production_restore_log`,
  `stage_b_checklist`, `photo`, `video`, `first_press_direction`, and `supply`.
  See [BENCH_TOOLS.md](BENCH_TOOLS.md#saved-records-and-packets).
  ```sh
  python3 tools/u3_packet.py meta.json /path/to/u3-combined-01.txt
  ```

### Exit evidence

- `stage_b_run.py` exits `0` (or standalone `bench_log.py u3` exits `0` on the
  combined log): alternating `[light] ... 上側` and `下側` across four taps,
  clean USB power cycle (`[boot]` / `[sleep]`), and fifth tap returning to
  `上側`, with no unexpected `[lock]`, reset, or brownout.
- With the runner, save `stage-b-checklist-01.txt`, all original segment
  captures and hashes, and `u3-combined-01.txt`. For a standalone run, keep
  the checklist output, original captures and combined analysis copy.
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
  (unexpected `[lock]`, repeated `[boot]`, unexpected ROM reset, brownout);
  a `boot`/`cycle` capture, child-process or integrity STOP listed in the
  Stage B runner guide; any physical hazard (heat, unusual smell, buzzing,
  binding, pushing against a stop, movement without a tap, press repeating
  after button release, or ESP32 reset during a press).
- **Immediate ordered shutdown** on STOP, interruption, unknown upload or
  any unfinished run (including when the runner prints
  `SERVO SUPPLY MAY STILL BE ON - SWITCH IT OFF`):
  1. Switch the external 5 V servo supply **OFF**.
  2. Unplug USB.
  3. Disconnect external power.
  4. Report observations and saved logs
     ([STAGE_B_RUNNER.md](STAGE_B_RUNNER.md#stop-conditions)).
- **Unfinished tap or unknown upload (exit `1`, not STOP):**
  - Tap segments (`t1`–`t5`) allow **one attempt only**. An empty, missing, or
    incomplete tap capture ends unfinished and goes straight to shutdown.
    Start a fresh `--run-dir` with all gates re-confirmed to retry the taps.
    If all taps and the cycle were saved, resume can finish analysis and
    shutdown without further taps.
  - For an unknown b4 upload only, retry once with
    `python3 tools/stage_b_run.py --resume DIR --allow-reupload b4` (typed
    reason, fresh gates, retyped port, typed `UPLOAD`).

---

## Steps 5–7 · Recorded U4, U5, and U6 sessions (`tools/session_recorder.py`)

Units U4, U5, and U6 are self-contained and may be run in **any order**,
subject to each unit's entry conditions. Their step numbers are for navigation.
The only unit-to-unit prerequisite in the index is a U2 pass before U3
([EVIDENCE_INDEX.md](EVIDENCE_INDEX.md), [U4_U6_SESSIONS.md](U4_U6_SESSIONS.md)).

**Important boundary:** `tools/session_recorder.py` is strictly offline. It
guides prompts, enforces typed gates, copies attachments, writes journals and
records, and invokes only the offline packet/calculator tools
(`u4_packet.py`, `bench.sh u5-calc`, `u5_packet.py`, `u6_packet.py`). It never
opens a serial port, never flashes firmware, and never monitors serial output;
you run `tools/bench.sh` and `tools/serial_capture.py` yourself at the bench
and record the results in the session. Start the recorder before following the
bench commands for your unit so its prompts track the setup and any temporary
flash.

Common recorder commands (each unit uses its own new directory with an
existing parent outside the checkout; use `--mode synthetic` in a separate
directory for rehearsals and supply the original mode when resuming):

```sh
python3 -B tools/session_recorder.py --unit U4 --mode real --run-dir /path/outside/repo/u4-run
python3 -B tools/session_recorder.py --mode real --resume /path/outside/repo/u4-run
python3 -B tools/session_recorder.py --mode real --resume /path/outside/repo/u4-run --restore confirmed
```

Exit codes: `0` handoff ready, `1` unfinished/paused, `2` refused/invalid, `3`
stopped. Enter `/pause` to pause or `/stop` to stop collection at any prompt;
use `--restore pending` before a temporary build, `--restore unknown` when
its outcome is uncertain, and `--restore confirmed` after physically
restoring production firmware. The guided unit flows save the pending state
before prompting for a temporary upload. Restoration can also be recorded
after STOP.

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
  # Optional timer peak ONLY AFTER all steady readings (last measured config only).
  # With USB only, pin supply disconnected:
  tools/bench.sh u2 PORT
  tools/bench.sh monitor PORT   # confirm [sleep], quit monitor, then unplug USB
  # Measure the timer peak using the pin supply through the meter, then
  # switch it off and disconnect it before reconnecting USB for restore:
  tools/bench.sh flash-main PORT
  tools/bench.sh monitor PORT   # confirm boot/sleep, quit monitor, then unplug USB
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
  the 60 s build was flashed. Use the recorder's restore prompts to confirm
  USB removal as well as the flash and boot/sleep check.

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
  # Round 1 (tracked ADC_CAL=1.00), then collect all six rows:
  tools/bench.sh u5 PORT
  tools/bench.sh monitor PORT
  # Quit the monitor before the next upload.
  # Round 2: substitute the matching ADC_CAL candidate printed by u5-calc.
  tools/bench.sh u5 PORT --cal CANDIDATE   # use --ratio R for a different divider ratio
  tools/bench.sh monitor PORT
  # After verification or a STOP, close the monitor and restore production.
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
- At every voltage in both rounds, record pack and pin voltages and press EN
  three times to collect three `[u5] volts=` readings. Follow the pin-voltage
  stop below before collecting serial readings.
- In a standalone run, save the five-column CSV from the quickstart.
  After Round 1, run
  `tools/bench.sh u5-calc round1.csv --rtop R_TOP_OHMS --rbot R_BOT_OHMS`
  to obtain the candidate for Round 2. If using an adjusted divider ratio,
  use the matching ADC_CAL candidate. After collecting all six Round 2 rows
  independently, run
  `tools/bench.sh u5-calc round2.csv --verify --cal CANDIDATE --ratio RATIO`
  with the actual Round 2 build constants. The optional offline packet is
  `python3 tools/u5_packet.py meta.json round1.csv round2.csv`.

### Exit evidence

- Recorder exits `0` (`"state": "handoff ready"`), with committed `round1.csv`,
  `round2.csv`, both `u5-calc` outputs and exit codes, `meta.json` (with
  measured `r_top_ohm` and `r_bot_ohm`, meter and supply models, both rounds'
  build constants, CSV SHA-256 pins, and wiring photo), copied wiring photo,
  saved `u5_packet.py` report, and confirmed production restore.
- Pass line: the median of the three serial readings at each remeasured
  Round 2 point is within `0.10 V` of the meter reading (`RESULT: PASS`, exit `0`;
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
  # Save a press boot log for the record. To use this capture helper,
  # first close the monitor and use a fresh output file.
  python3 tools/serial_capture.py --port PORT --out press-serial.txt --seconds 30 --reset

  # Stop the bench sketch and close the monitor or capture before restoring.
  # Restore after U6 or after a STOP once the bench is safe:
  tools/bench.sh flash-main PORT
  tools/bench.sh monitor PORT
  ```
- Follow the U6 quickstart for direction A, swing and clearance checks.
  Start at the bench default of 11 degrees and increase in 2-degree steps
  if a press falls short. Record both sides' clearance and scale readings,
  then count a consecutive 20-cycle run on the dummy rocker. Keep the
  required press boot log and the cycle video.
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

### Bench study results

- [Tuning table (#235)](OFFSET_MITIGATION.md#bench-tuning-margins-issue-235) compares modeled first-touch and full-press margins across candidate swings.
- [Offset mitigation study (#216)](OFFSET_MITIGATION.md#per-unit-results-81-rows-per-option) compares how shims, bracket seating, and rest angle affect required swing and rest clearance.
- [Combined stack (#220)](OFFSET_MITIGATION.md#combined-variation-at-the-grid-corners-issue-220) shows how full seating compensation brings all eight modeled shaft-offset, foam-thickness, and print-tolerance corners back to nominal swing.
- [Foam ageing sweep (#228)](OFFSET_MITIGATION.md#foam-compression-with-ageing-issue-228) shows how thinner modeled foam reduces both required swing and rest clearance.
- [Adhesive pad tilt sweep (#254)](OFFSET_MITIGATION.md#adhesive-pad-tilt-and-seating-offset-issue-254) shows how tilt leaves a spread in required swing even when seating compensation cancels the offset at the pad midpoint.
- [Horn spline seating sweep (#266)](OFFSET_MITIGATION.md#horn-spline-seating-and-shaft-offset-issue-266) shows how seating the horn one tooth off gives one pad negative rest clearance and pushes the other pad's required swing above the tuning window at every tested shaft offset.
- [Rocker stiffness scale sweep (#293)](OFFSET_MITIGATION.md#rocker-stiffness-issue-293) shows how greater modeled travel after first touch increases required swing, with the highest tested scale exceeding the tuning window.
- [Servo torque scale sweep (#300)](OFFSET_MITIGATION.md#servo-torque-scale-issue-300) shows how tangential pad force and its wall-directed projection scale linearly with servo torque at fixed geometry and swing.
- [Worst-case corner summary (#306)](BENCH_TOOLS.md#bench-setup-commands) compares modeled required swing and tuning margins for nominal, adverse, and favourable cases, with full press unreachable at the combined adverse corner.
- [Per-axis contribution ranking (#310)](BENCH_TOOLS.md#bench-setup-commands) ranks modeled full-press margin loss one adverse input at a time, with shaft offset, foam thickness, felt compression, and plate protrusion tied for the largest loss.
- [Printed arm flex sweep (#318)](OFFSET_MITIGATION.md#printed-arm-flex-issue-318) shows how each degree of modeled arm deflection adds one degree of commanded swing to reach full press, while the first-touch threshold stays fixed.
- [Servo command lag sweep (#323)](OFFSET_MITIGATION.md#servo-command-lag-issue-323) shows how modeled lag reduces effective swing and press depth at hold start, with every tested nonzero lag case beyond first touch and short of full press.
- [Rocker pivot offset sweep (#331)](BENCH_TOOLS.md#bench-setup-commands) shows how moving the modeled pivot toward the upper pad increases its tilted rest clearance, first-touch swing, and full-press swing while decreasing all three for the lower pad and keeping both flat rest clearances fixed.
- [Wall plate dome sweep (#338)](BENCH_TOOLS.md#bench-setup-commands) shows how greater modeled outward rise reduces flat and out-tilted rest clearances and first-touch swing equally for both pads.
- [Adhesive bracket creep sweep (#346)](OFFSET_MITIGATION.md#adhesive-bracket-creep-issue-346) shows how greater modeled outward drift increases the swing required for full press and reduces first-touch and full-press margins at each sampled month.
- [Unmitigated Monte Carlo distribution (#351)](BENCH_TOOLS.md#bench-setup-commands) reports a median modeled full-press swing of 15.10° across reachable draws.
- [Mitigated Monte Carlo variant (#354)](BENCH_TOOLS.md#bench-setup-commands) applies bracket seating cancellation to the same draws, with 39.73% in the tuning window and a median modeled full-press swing of 12.97° across reachable draws.
- [Correlated Monte Carlo variant (#385)](BENCH_TOOLS.md#correlated-monte-carlo) correlates shaft offset and pad tilt on the same draws, with 30.35% (correlation 0), 32.13% (0.5), and 34.89% (0.9) in the tuning window and median modeled full-press swings of 15.10°, 15.19°, and 15.17°, while full seating cancellation leaves the mitigated distribution unchanged.
- [Extended Monte Carlo variant (#432)](BENCH_TOOLS.md#tolerance-axes-monte-carlo) adds modeled horn length (±0.5 mm) and adhesive tape thickness (0.8–1.2 mm) tolerance axes to the same draws, with 29.22% in the tuning window (1/10,000 unreachable) and a median modeled full-press swing of 15.13° across reachable draws unmitigated, or 38.88% in window (0 unreachable) and a 12.98° median under full seating cancellation (which removes the tape tolerance offset while horn tolerance remains).
- [Servo horn torsional flex sweep (#362)](OFFSET_MITIGATION.md#servo-horn-torsional-flex-issue-362) shows how each degree of modeled horn twist reduces effective swing and full-press margin by one degree and adds one degree of commanded swing to reach full press, while the first-touch threshold and margin stay fixed.
- [Asymmetric pad radius sweep (#370)](OFFSET_MITIGATION.md#asymmetric-pad-radius-issue-370) shows how lengthening one modeled pad radius reduces its flat and out-tilted rest clearances, first-touch swing, and required swing (and shortening it increases all four) while leaving the nominal pad unchanged.
- [Vertical centre offset sweep (#378)](OFFSET_MITIGATION.md#vertical-centre-offset-issue-378) shows how placing the modeled servo centre above rocker-centre height reduces the upper pad's out-tilted rest clearance, first-touch swing, and required swing while increasing all three for the lower pad (and placing it below reverses the effect), with both flat rest clearances fixed.
- [Seating-cancellation fraction sweep (#400)](OFFSET_MITIGATION.md#seating-cancellation-fraction-sweep-issue-400) shows how increasing modeled per-unit seating cancellation from 0% to 100% narrows the 81-row required-swing range from 5.47–22.70° (27/81 in the 11–15° tuning window) to 11.00° (81/81 in window), with 75% cancellation bringing all 60 non-negative-displacement rows inside the window.
- [Combined plate dome and vertical centre offset sweep (#408)](OFFSET_MITIGATION.md#combined-plate-dome-and-vertical-centre-offset-issue-408) shows how pairing modeled plate dome heights (0–1.5 mm) with vertical centre offsets (−3 to +3 mm) spans 1.12–2.62 mm flat rest clearance, −0.28 to +1.61 mm out-tilted rest clearance, −0.87° to 5.27° first-touch swing, and 4.80°–11.78° required swing across the 20 combinations, with a nonzero vertical offset at 1.5 mm dome height reinforcing negative out-tilted rest clearance on one pad while partially offsetting it back to positive clearance on the opposite pad.
- [Horn length tolerance sweep (#416)](OFFSET_MITIGATION.md#horn-length-tolerance-issue-416) shows how varying modeled horn hole position by ±0.5 mm around the 26 mm nominal pad radius spans 2.26–2.97 mm flat rest clearance, 1.06–1.77 mm out-tilted rest clearance, 3.35°–5.94° first-touch swing, 9.43°–12.70° required swing, and 3.70–3.87 N wall-directed force projection at the required swing, with a shorter horn requiring more swing and giving a slightly lower projection.
- [Adhesive tape thickness tolerance sweep (#424)](OFFSET_MITIGATION.md#adhesive-tape-thickness-tolerance-issue-424) shows how varying modeled adhesive tape thickness by ±0.2 mm around the nominal 1 mm foam case (0.8–1.2 mm) spans 3.42–3.82 mm flat rest clearance, 2.22–2.62 mm out-tilted rest clearance, 7.40°–8.87° first-touch swing, and 14.29°–16.07° single-point required swing (crossing the 15° top of the 11–15° tuning window between 0.9 and 1.0 mm), while the 27-row grid range shifts from 8.33°–21.56° to 9.84°–23.89° with 9/27 (33.33%) in window at all five stated points.
- [Combined foam tape and pad felt thickness sweep (#440)](OFFSET_MITIGATION.md#combined-foam-tape-and-pad-felt-thickness-issue-440) shows how pairing modeled foam tape thicknesses (0–1.2 mm) with remaining arm pad felt thicknesses (2.0–1.0 mm) stacks linearly on rest clearances (2.62–4.82 mm flat, 1.42–3.62 mm out-tilted) while spanning 4.60°–12.80° first-touch swing, 11.00°–21.02° required swing (+10.02°, or +0.78° above the 9.24° sum of single-axis increases), and 2.76–3.80 N wall-directed force projection across the 24 combinations, with simultaneous foam and felt compression acting in opposite directions.
- [Servo rest-angle trim sweep (#448)](OFFSET_MITIGATION.md#servo-rest-angle-trim-issue-448) shows how trimming the modeled 90° servo rest angle by ±3° (87°–93°) shifts both spokes in opposite directions, spanning 1.68–3.60 mm flat rest clearance, 0.48–2.40 mm out-tilted rest clearance, 1.60°–7.60° first-touch swing, and 8.00°–14.00° required swing (1:1 with trim) across the two pads, with ±4° reaching the 15.00° top of the 11–15° tuning window on the farther pad and trims past ±4.60° losing positive out-tilted rest clearance on the closer pad.
- [Horn spline tooth count sweep (#456)](OFFSET_MITIGATION.md#horn-spline-tooth-count-issue-456) shows how varying modeled horn spline tooth count across 20, 25, and 30 teeth (18.00°, 14.40°, and 12.00° per tooth) under a ±1-tooth seating offset keeps the closer pad at negative rest clearance (−2.17 to −0.81 mm flat, −3.37 to −2.01 mm out-tilted), negative first-touch swing (−13.40° to −7.40°), and negative required swing (−7.00° to −1.00°), while the farther pad spans 6.84–9.20 mm flat rest clearance, 5.64–8.00 mm out-tilted rest clearance, 16.60°–22.60° first-touch swing, and 23.00°–29.00° required swing, remaining above the 11–15° tuning window throughout.
- [Combined rest-angle trim and shaft offset sweep (#464)](OFFSET_MITIGATION.md#combined-rest-angle-trim-and-shaft-offset-issue-464) shows how pairing modeled shaft-offset deltas (−1, 0, and +1 mm) with deliberate 90° servo rest-angle trims (±3°, 87°–93°) spans 0.68–4.60 mm flat rest clearance, −0.52 to +3.40 mm out-tilted rest clearance, −1.69° to 11.13° first-touch swing, and 4.24°–18.17° required swing across the 21 combinations, with restoring one pad to 11.00° at the ±1 mm shaft-offset corners requiring −4.17° (85.83° rest angle) at −1 mm and +3.76° (93.76° rest angle) at +1 mm while shifting the opposite pad to 19.34° or 3.48° (−0.75 mm out-tilted rest clearance) so no single trim restores both pads simultaneously at any nonzero shaft offset.
- [Rest-angle trim mitigation Monte Carlo view (#472)](BENCH_TOOLS.md#rest-trim-mitigation-monte-carlo) draws a deliberate servo rest-angle trim uniformly within ±3° (the `--rest-trims` range) on top of the same seed 351 draws, with 28.56% in the tuning window (0 unreachable) and a median modeled full-press swing of 15.15° across reachable draws unmitigated, or 36.55% in window (0 unreachable) and a 12.96° median under full seating cancellation; the trim range is a descriptive analysis input, not a recommended setting.
- [Monte Carlo per-axis contribution ranking (#480)](BENCH_TOOLS.md#mc-axis-ranking-monte-carlo) holds each of the six studied axes at nominal in turn against the same seed 351 draws and ranks them by required-swing standard deviation reduction from 4.92° (IQR 6.61°) unmitigated, led by shaft offset (0.85°, 25.4%) and plate protrusion offset (0.83°, 24.9%), or from 3.66° (IQR 5.14°) under full seating cancellation, led by plate protrusion offset (0.96°, 43.9%) with shaft offset and foam thickness contributing nothing; reductions need not sum to the total spread because axes interact, and the ranking is descriptive analysis only.
- [Per-unit seating-cancellation fraction Monte Carlo view (#488)](BENCH_TOOLS.md#mc-cancel-fraction-monte-carlo) draws a `#216` bracket seating-cancellation fraction uniformly within 0–100% per draw on top of the same seed 351 draws, with 35.93% in the tuning window (0 unreachable) and a median modeled required swing of 14.03° across reachable draws, between the fixed 0% row (30.35% in window, 15.10° median) and the fixed 100% row (39.73% in window, 12.97° median); the fraction range is a descriptive analysis input, not a measurement or a recommended setting.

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
- Author a `bench-evidence-index/1` `index.json` with the status for every
  unit U2–U6 and paths relative to the index directory, with all indexed
  files under that directory. Follow the per-status artifact requirements in
  [EVIDENCE_INDEX.md](EVIDENCE_INDEX.md#rules).
- For the U5 bundle checks, the two CSV hashes in the U5 metadata must
  identify the indexed CSVs and `wiring_photo` must equal the indexed
  photo's relative path. If the bundle layout changes that path, use a copy
  of the recorder metadata with the bundle path and retain the original.

### Tool or document to use

- Reference: [EVIDENCE_INDEX.md](EVIDENCE_INDEX.md) and
  [BENCH_TOOLS.md](BENCH_TOOLS.md#evidence-checks).
- Commands:
  ```sh
  # Optional: pin unhashed artifacts in a new copy in the same directory.
  python3 tools/evidence_hash.py /path/to/index.json --out /path/to/index-pinned.json
  # Validate index structure, hashes, analyzers (U2/U3/U4/U6) and U5 bundle references:
  python3 tools/evidence_index.py /path/to/index-pinned.json --u5-meta /path/to/u5-meta.json
  # Cross-check U5 index status against u5_packet.py and u5-calc:
  python3 tools/u5_crosscheck.py /path/to/index-pinned.json /path/to/u5-meta.json
  ```
  If skipping hash pinning, use the original `index.json` in the last two
  commands.

### Exit evidence

- `evidence_index.py` exits `0` (valid real index with every unit U2–U6
  recorded; read the reported statuses—exit `0` includes recorded fail or
  conditional outcomes, whereas exit `1` means unperformed/incomplete units).
- `u5_crosscheck.py` exits `0` when a real U5 pass agrees with
  `u5_packet.py`, `3` when a real U5 fail agrees, or `1` when U5 is
  unperformed or incomplete. Preserve each unit's reported status.
- Human review completed for every item the index does **not** enforce:
  production restore logs (`restore_log.py` / `u2_packet.py`), photo and video
  contents, per-configuration U4 photos, U2 interval and board marking, U3
  first-press direction and supply, U5 resistor/instrument records, and U6
  press boot log contents ([EVIDENCE_INDEX.md](EVIDENCE_INDEX.md#not-enforced)).

### What to do on a stop

- **Triggers:** exit `2` for an invalid input such as a missing or escaping
  path, bad hash, mislabelled media extension, duplicate nonempty media bytes,
  U3 timestamp earlier than the earliest U2 timestamp, analyzer/status
  disagreement, U5 metadata mismatch, or a synthetic marker in a real-labelled
  artifact. Exit `4` identifies a valid synthetic example.
- **Action:** preserve the original captures and records. Correct the bundle
  references or claims to match the saved evidence, or collect missing real
  evidence before rerunning the checks.

---

## Step 9 · Wall trial and battery-operation handoff

- **Wall trial:** after U6 passes, follow [ASSEMBLY.md §6](ASSEMBLY.md#6-wall-trial)
  and the [CAD wall-trial instructions](../cad/light_switch/README.md#wall-trial-v1-after-the-rig-passes).
  Test the re-peelable adhesive in an inconspicuous spot, then mount the
  bracket to the right of the real switch. Apply the
  [acceptance criteria](LIGHT_SWITCH.md#acceptance-criteria-fixed-before-testing):
  20/20 consecutive toggles, no double toggles, full manual travel with
  normal effort at rest, and trace-free removal. The roadmap also calls for
  a repeated-push soak ([M2](../ROADMAP.md#m2---light-switch-pusher-first-priority-issue-7)).
- **Firmware tuning:** send back the U5 and U6 results for review. The PM
  applies the reviewed ADC calibration and any divider-ratio change per the
  U5 quickstart. The U6 validator proposes swing and upper-press sign only
  when its conditions are met. See the parameter-adjustment instructions in
  [firmware/README.md](../firmware/README.md) and the existing
  [light-press state checks](LIGHT_SWITCH.md#bench-tests-with-u3u6).
- **Power decisions:** use the U4 steady-current bands and U6 measurements
  as described in [POWER_BUDGET.md](POWER_BUDGET.md). The firmware guide
  describes the pack profiles, divider and GPIO27-controlled servo rail.
  Its first-hardware-check list includes verifying FET polarity and no
  voltage on the servo rail during sleep. The ESP32 battery power path
  still needs a design. Keep USB disconnected whenever powering the ESP32
  through a supply pin, as in the [U4 quickstart](BENCH_QUICKSTART.md#u4---deep-sleep-current-about-30-45-min).
- **Light-button behavior:** the first press after full power loss is upper.
  Depending on rocker position, that press can leave the light unchanged and
  the following press resumes normal alternation. Tap GPIO33 and release it.
  A held or stuck button can repeatedly wake the board and drain the battery
  ([LIGHT_SWITCH.md](LIGHT_SWITCH.md#state-and-rules),
  [firmware/README.md](../firmware/README.md#static-safety-audit-103)).
- **Remaining work:** the roadmap calls for a forced-low test of notify-only
  WiFi alerts in [M2](../ROADMAP.md#m2---light-switch-pusher-first-priority-issue-7)
  and pack-voltage logging in [M3](../ROADMAP.md#m3---battery-estimation-validation-issue-6).
  See the gaps below for the handoffs still missing a procedure or record.

---

## Gaps

1. **Manual evidence assembly.** Stage A and B suggest packet commands for
   completed real runs. The operator writes their metadata and invokes the
   commands. The operator also assembles the index across runs and reconciles
   the U5 wiring photo path when moving evidence into a bundle. The index
   does not check production restore or the other manual evidence named in
   [EVIDENCE_INDEX.md](EVIDENCE_INDEX.md#not-enforced).

2. **Manual hardware actions and restore checks for U4–U6.** The
   [recorders](U4_U6_SESSIONS.md) consume saved readings and files. The
   operator performs uploads and captures and confirms production restore.
   No recorder runs a serial restore check.

3. **Battery power-path design and verification procedure.** The
   [firmware guide](../firmware/README.md) describes the servo FET rail,
   calls for a sleep-voltage check and leaves the ESP32 battery supply
   design open. U4 configuration (c) can be recorded as `not built`.
   A schematic, parts selection and procedure for verifying the complete
   battery and servo power paths are still missing.
   [POWER_BUDGET.md](POWER_BUDGET.md#event-costs) also leaves light-press
   current and duration to be measured at U6. The U6 record and recorder have
   no dedicated fields for those measurements.

4. **Wall-trial and battery-startup records.** The wall-trial instructions
   give the mounting steps and acceptance criteria. There is no dedicated
   record sheet, validator or evidence-index entry for that trial. Battery
   startup has no end-to-end checklist, and the light-switch-only build has
   no documented way to perform the firmware's battery-replacement reset
   gesture if the GPIO32 lock button is absent.

5. **Field installation and follow-up.** The wall design specifies a separate
   ESP32 and battery case connected by cable, with no enclosure or
   cable-routing design in [the CAD directory](../cad/light_switch/).
   The firmware guide covers notification setup and the roadmap calls for a
   forced-low notification test and field battery logging. The test
   procedure and off-USB logging and record formats remain open.
