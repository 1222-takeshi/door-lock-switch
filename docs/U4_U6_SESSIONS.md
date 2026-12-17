# Script-led U4–U6 recording sessions

Design for [issue #185](https://github.com/1222-takeshi/door-lock-switch/issues/185).
Each invocation guides one unit. The owner can run U4, U5 and U6 in any
order, subject to that unit's prerequisites. The
[bench quickstart](BENCH_QUICKSTART.md) governs the bench procedure and
the existing tools govern measurement outcomes.

## Shared recorder core

The shared recorder lives in `tools/session_recorder.py`. The CLI creates
or resumes a run and prints its state as JSON on stdout. U4 and U5 prompts
and operator messages go to stderr. Use a new directory
with an existing parent outside the checkout. Select U4, U5 or U6 on
creation and supply the original mode on every resume. The optional unit
on resume must match the journal.
[Issue #196](https://github.com/1222-takeshi/door-lock-switch/issues/196)

```sh
python3 -B tools/session_recorder.py --unit U4 --mode synthetic --run-dir /tmp/u4-example
python3 -B tools/session_recorder.py --mode synthetic --resume /tmp/u4-example
```

Use `--stop` to end measurement collection permanently. Use
`--restore pending` before a temporary change and `--restore unknown` if
its outcome is uncertain. Use `--restore confirmed` to record production
restoration separately, including after STOP. U4 asks for the USB transition
and then the owner's `flash-main`, boot/sleep and USB removal confirmation.
Exit `0` means handoff ready, `1` unfinished, `2` refused and `3` stopped.

- Unit implementations can use `open_session()`, `answer()`, `prompt()`
  and `gate()`. Each event identifies its step or group. Roles identify
  fields and attachments such as `U4.b.photo`. Decimals are stored as
  exact strings with a decimal type tag and refused beyond 1e±100. Integers, explicit choices and
  text keep their own types. Blank input leaves an unanswered role
  missing. Zero and `no` remain answers. Prompts accept `/pause` and
  `/stop`. EOF and Ctrl-C at a prompt save a pause.
- One writer holds the run-directory lock. The versioned JSON Lines
  journal records UTC timestamps and a checksum chain. Resume verifies
  the journal, checkout path and HEAD commit, mode, and every committed
  local file. Gate attestations stay in the journal and must be collected
  again after resume.
- `attach()` copies saved regular files. `publish()` and `publish_json()`
  write generated files. The recorder flushes and publishes each file
  under a fresh name before journaling its relative path, role and
  SHA-256. Resume refuses missing, changed and symlinked files. A final
  journal entry without its newline is discarded after verification.
  Unpublished files stay on disk and appear in the report. A later write
  gets a fresh name.
- `report()` accepts the unit implementation's required answer,
  attachment and gate roles. It reports missing roles, outstanding
  restore status, unpublished files and any saved packet exits. Intake
  refuses empty or unreadable attachments by role. File checks cover
  availability and byte identity. The owner reviews contents and
  provenance.
- File names identify the run mode, and `publish_json()` stamps the
  corresponding `synthetic` flag. Real intake refuses recorder-named
  synthetic copies and the evidence tools' `SYNTHETIC` byte marker.
  `run_packet()` accepts only committed local inputs for the selected
  unit's fixed offline packet tool and checks the metadata mode before
  starting it. This Python API saves the report and diagnostics, exit
  and ordered input hashes.

The CLI guides U4, U5 and U6 from prerequisites to handoff.

## Session interface

The recorder takes a unit and a new run directory outside the
checkout, or resumes an existing directory. It shows one step at a time,
labels inputs with units and side or configuration, and offers explicit
pause and STOP choices. Prompt for instrument readings, observations and
existing attachment paths. Carry shared setup details forward within a
session after confirmation. Blank required answers stay missing. Zero and
`no` are recorded answers. Use finite decimals for measurements, integers
for counts and explicit choices for observations. Allow skipping only where
the source instructions do.

The owner follows the linked bench instructions, including any temporary
builds and the manual `UPLOAD` prompt. The recorder only reads saved files,
writes session files and invokes offline tools. Physical confirmations are
operator attestations. A missing prerequisite pauses the session. On a
documented stop, the owner follows the bench guide immediately. The recorder
preserves observations and any available files and ends measurement prompts,
even if there is too little data for a packet.

## U4 · Deep-sleep current

Follow the [U4 quickstart](BENCH_QUICKSTART.md#u4---deep-sleep-current-about-30-45-min)
at the bench. Enter `/pause` to save progress or `/stop` to end collection.
During steady observations enter `/wake`, `/fuse`, `/unsettled` or `/high VALUE`
(in mA) to record a documented stop. A current reading above 1.0 mA also records
a STOP. Time the observation at the bench and enter each one-minute reading
when prompted. On resume, confirm the active setup again. Enter `restart` at
the configuration transition prompt if the saved setup has changed. An
interrupted observation starts again at minute one. For LED or regulator
details you cannot read, enter `unreadable`.

- **Before steady readings:** confirm the production 6 h build and observed
  boot/sleep with USB only. Confirm GPIO35 tied LOW, the other inputs in
  their documented idle states and the lock side disconnected. Close the
  monitor and unplug USB before the pin supply goes on. Confirm supply off
  for configuration changes and physically disconnected before reconnecting
  USB. Follow the quickstart's meter range, settling and observation steps.
- Prompt for configurations `a`, `b`, `c` in order. For each measured
  configuration record wiring, board supply path and measured V, meter and
  range, reported steady mA or low/high range, five one-minute mA readings
  and a photo. Record LED and regulator markings when readable. For `c`,
  confirm the servo supply is off, or explicitly record `"not built"` if
  the FET circuit is absent. Surface the quickstart's wake, high reading,
  blown fuse and unsettled reading stops before prompting for more data.
- After the steady configurations, record `skipped`, `not measurable` or
  the optional timer peak in mA and duration in seconds, tied automatically
  to the last measured configuration. Before the owner starts the temporary
  60 s build, save a pending production restore and repeat the USB/supply
  transition check. Set `timer.flash_main_restored` only after the owner
  confirms `flash-main`, boot/sleep and USB removal per the quickstart.
- Write `record.json` with `synthetic` and run `u4_packet.py record.json`,
  which calls `u4_current.py`. Retain the packet's pass, conditional or
  fail. Keep timer observations distinct from the steady samples. The JSON
  status names any committed record and packet. A complete steady record
  can produce a packet while the timer decision or restore is outstanding.
  Handoff requires those items as well as the steady record and photos.

## U5 · Battery ADC calibration

Follow the [U5 quickstart](BENCH_QUICKSTART.md#u5---battery-adc-calibration-about-30-45-min)
at the bench. Start with a new run directory outside the checkout. Use
`--mode synthetic` with a separate directory for a rehearsal.

```sh
python3 -B tools/session_recorder.py --unit U5 --mode real --run-dir /tmp/u5-run
python3 -B tools/session_recorder.py --mode real --resume /tmp/u5-run
```

After completing the quickstart's `flash-main` restore, record the owner's
confirmation with the original mode. This also works after STOP.

```sh
python3 -B tools/session_recorder.py --mode real --resume /tmp/u5-run --restore confirmed
```

- **Before each round:** confirm the actual divider is fitted as documented
  and share ground before connecting the adjustable supply. USB powers the
  ESP32. The adjustable supply feeds the divider input. Record measured
  out-of-circuit R_TOP and R_BOT in ohms, meter and supply models and the
  wiring photo with the initial setup. Record the actual build's ADC_CAL
  and DIVIDER_RATIO for each round. The recorder saves a pending production
  restore before the owner begins the first temporary build.
- At 4.0, 4.5, 5.0, 5.5, 6.0 and 6.6 V in each round, prompt for measured
  pack V, pin V and three serial V readings. The recorder checks the
  pin-voltage stop before collecting serial readings. Enter `none` at a
  serial prompt if there are no `[u5]` lines. A blank pauses at an incomplete
  point. A resume repeats that point in full after the physical confirmations.
  If the same setup can no longer be confirmed, use a fresh run directory
  to collect fresh rounds. Save completed rows in order using the existing
  five-column CSV format. Run `bench.sh u5-calc` on the first round with the
  entered build constants and resistor values. Preserve the output and
  surface its candidate and optional ratio pairing. Candidate-mode exit 4
  is a voltage stop.
- After the operator confirms the candidate build and actual constants,
  collect an independent remeasurement of all six points. Run `u5-calc
  --verify` with the verification build values. Preserve both calculator
  reports and exits. On failure, retain the tables and follow the
  quickstart's stop instructions.
- Generate `round1.csv`, `round2.csv` and strict `u5-packet/1` `meta.json`
  with both CSV SHA-256 values, the four build values and the setup fields
  above. Run `u5_packet.py meta.json round1.csv round2.csv`. It checks the
  pairing and distinct CSV contents and reruns the calculator. Its proposed
  constants are review output. The JSON status names committed CSVs,
  calculator reports, metadata and packet. A packet can be saved while
  restore is pending. Handoff requires both rounds, the wiring photo,
  a valid packet for the selected mode and confirmed production restore.

## U6 · Printed rig and tuning

- **Before powered tuning:** confirm the owner has printed approved set A
  and completed its checks and the [assembly procedure](ASSEMBLY.md),
  including the dummy rocker, felt, horn at rest, layout and clearance.
  The [printing manifest](../cad/light_switch/PRINTING.md#before-printing-a1)
  supplies the A1 servo measurement and report-before-print condition.
  A saved `servo_packet.py` report can accompany that check. The owner
  confirms print and assembly readiness. Set B requires separate approval.
- Confirm the separate regulated 5 V servo supply, common ground, wiring
  check with power off, and clear hands and cables. Show the quickstart's
  auto-cycle warning before any powered step. The owner controls power and
  the serial commands. Save a pending production restore before the owner
  begins the U6 sketch upload. Surface the documented contact, drag, stall,
  buzz and reset stops even when the final record is incomplete.
- Record setup and tuning notes from the [record sheet](U6_RECORD.md).
  Prompt for direction A and derive `upper_press_sign` from it. Ask for
  upper/lower swing (deg), rest clearance (mm) and scale readings (g),
  converting to N with the sheet's factor and preserving the raw readings.
  Record manual travel, drag, reset/brownout and supply, and the number
  observed, successful single toggles and double toggles from the
  consecutive final run. Force is descriptive. The validator supplies any
  firmware proposal.
- Import the rig, clearance and scale photos, 20-cycle video and saved
  press boot log. Generate `record.json` in the validator format and
  `meta.json` for `u6_packet.py meta.json record.json`, with `synthetic` and
  the rig photo and video references. The packet invokes `u6_record.py`.
  Record the owner's production restore confirmation in the session.
- A fault stop (heat, buzz, binding, contact, drag, unexpected motion or
  reset) keeps the production restore pending. Handoff is ready once every
  role is saved, restore is confirmed and the validator recorded a pass (`0`)
  or fail (`3`). An invalid or incomplete record (`2`, for example a trial
  other than 20 cycles) is not handed off. The JSON status shows
  `validator_exit`, read from the saved packet because a synthetic packet
  always exits `4`.

## Saved files and recovery

- Save a versioned journal with unit, real or synthetic mode, checkout
  commit, step or measurement group, typed answers, gate attestations and
  UTC timestamps. Use one writer per directory. Flush each journal event
  before advancing. Publish completed files atomically before journaling
  their relative path, role and SHA-256. Copy attachments into the directory with unique
  names. Keep packet output, the tool exit and diagnostics, along with the
  hashes of their inputs. Use the existing JSON and CSV contracts.
- On resume verify the journal and all committed file hashes, paths, mode and
  checkout before using any saved step. Refuse corrupt state, missing or
  changed committed files and symlinked paths. Ignore and report an
  interrupted final journal entry or an unpublished output, keeping any
  orphaned file apart from committed evidence. Rebuild only unpublished
  derivatives from verified inputs, using fresh filenames.
- Reconfirm current physical gates after interruption, including wiring,
  power, build and rig as applicable. Keep completed groups with verified
  inputs. Restart any interrupted continuous observation as a whole
  (U4 sample window or U6 consecutive trial). Resume U5 at the next point
  only after confirming the same divider and build for that round. Keep
  partial readings as history. If the setup cannot be confirmed, collect
  a fresh group and any dependent groups. A STOP is terminal for measurement
  collection. A pending or unknown restore stays visible across exits and
  resume until the owner confirms production restoration, including after
  a STOP. Recovery never triggers hardware actions.
- Report missing fields and attachments by role
  (for example `U4.b.photo`, `U5.round2.point_6.6` or `U6.press_boot_log`),
  as well as any unconfirmed gates or restore. Check references against
  the local copies and report unreadable or empty attachments. File checks
  establish availability and byte identity. The owner reviews contents and
  provenance. Preserve the packet verdict alongside session state
  (unfinished, stopped or handoff ready). A valid packet alone cannot
  clear missing items or a pending restore.
- The run directory is the handoff. For an existing evidence index, use
  `evidence_index.py` and, for U5, `u5_crosscheck.py` with the generated
  metadata to verify the assembled bundle. `evidence_hash.py` can fill
  unpinned entries in a new index copy. See the
  [index rules](EVIDENCE_INDEX.md) for its artifact requirements and limits.

## Synthetic test plan

Exercise the recorder in temporary directories using scripted answers,
fixture attachments and existing U4/U6 fixtures and U5 sample CSVs. Use
`PATH=/usr/bin:/bin` and the real offline validators. Mark synthetic sessions
and emitted packets as synthetic from creation. Assert recorder child commands
are limited to offline tools and no device or printer is accessed.

| Scenario | Expected behavior |
|---|---|
| All three unit formats | Inputs generate consumable JSON/CSV and stable hashes. Complete synthetic packets identify examples. Raw validator reports match direct invocation on the same measurements. |
| U4 variants | Measured `c` and `not built` both work. Exercise the existing current bands, per-configuration photo checks, skipped timer and a pending restore after an optional timer attempt. |
| U5 rounds | Preserve candidate and verification outputs with matching CSV pins. Reuse pass/fail samples, reject identical or swapped rounds and wrong build pairing, and stop on raw candidate exit 4. |
| U6 run | Verify direction/sign and grams-to-newtons mapping. Missing press log or video blocks handoff. Exercise a reset/drag stop on an incomplete record and the validator's count and clearance rules on complete records. |
| Prerequisites | Refuse advancement for unconfirmed power, temporary build, or printed and assembled rig checks. Recheck the gates on resume. |
| Interrupt and resume | Pause mid-input, mid-observation and during output publication. Keep completed groups; restart interrupted continuous observations. Refuse changed hashes, checkout or mode. Preserve pending restore, a prior STOP and original evidence. |
| Intake and integrity | Report blanks, malformed numbers, empty or missing attachments and symlinked paths. Reject concurrent writers and distinguish absent input from a committed file lost after a checkpoint. |
| Mode and outcomes | Synthetic examples cannot become physical evidence. Preserve packet diagnostics for invalid data and distinguish incomplete handoff, packet failure and a safety stop. |
