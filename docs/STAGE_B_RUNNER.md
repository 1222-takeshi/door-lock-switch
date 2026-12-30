# Stage B runner (U3)

Use a terminal and a new directory outside the checkout. Resume uses the
original run directory and segment duration.

```sh
python3 tools/stage_b_run.py --run-dir NEW --u2-log FILE --restore-log FILE [--segment-seconds N]
```

The runner journals the commit, checks the toolchain and the two saved logs,
collects the typed gates, saves and prints the checklist, and records the port.
Type `photo-review` and `u3-go` at their gates, then enter the corresponding
reference on the next line. The port is typed in full and typed again before
the upload. The runner then hands the terminal to `tools/bench.sh flash-main`,
which asks for the typed upload word itself; the runner never writes it and never
feeds a child's stdin. It then takes the `boot` capture, asks for
`servo-power-on`, takes taps `t1` to `t4` (one attempt each, with a cumulative
`u3-partial-NN.txt` analysis after each), asks for `servo-power-off`, the USB
power cycle and the port again, takes `cycle`, asks for `servo-power-on` and
takes `t5`. It writes `u3-combined-01.txt`, analyzes it with `bench_log.py u3`,
asks for `servo-power-off` and `power-down`, takes the final typed notes and
prints a summary. A full run that ends with exit `0` prints a
`u3_packet.py` command line and never runs it. The result is serial evidence only.

Exit `0` complete, `1` unfinished (an unconfirmed gate, an incomplete log, an
unknown upload, or an empty, missing or incomplete **tap** capture), `2` refused,
`3` STOPPED, `130` interrupted. STOP and every unfinished exit print the shutdown order,
and `SERVO SUPPLY MAY STILL BE ON - SWITCH IT OFF` while the journal's
`servo_power_pending` is set.

It changes no pass or stop criterion, workflow, firmware or CAD file. The
criteria stay in the [U3 quickstart](BENCH_QUICKSTART.md#u3---wiring-wake-light-servo-about-30-min)
and the [wiring guide](BENCH_WIRING.md#b--only-after-u2-passes-and-production-boot-and-sleep-are-verified).

## Goals and non-goals

- One script leads one **U3 session** after Stage A: prerequisite check, power
  and wiring gates, production upload, bounded captures, five single taps, a USB
  power cycle, analysis and observations, shutdown.
- It never decides that anything is true. Wiring, photos, remote review,
  horn motion, heat and smell are the operator's typed reports. The log result
  is serial evidence only, as in Stage A.
- It never powers anything. Every power change (USB, external 5 V) is done by a
  person and confirmed by a typed word. The script cannot see or switch power.
- Not in scope: rewiring (see [Entry](#entry-and-what-the-session-assumes)), U4
  and later units, the lock side, packet metadata, the evidence index, changing
  `bench.sh`, the analyzers or the checklist.

## Reuse

| Need | Existing piece | Used as |
|---|---|---|
| Nine Stage B confirmations | `tools/stage_b_checklist.py` | Its `ITEMS` wording is loaded by path, as Stage A loads `CONFIRMATIONS`. The tool itself is run once, with all nine flags, and its output is kept. It must exit `0`. |
| Repo and toolchain findings | `tools/preflight.py`, `tools/bench.sh doctor` | Subprocess; exit `0` required. |
| Prerequisite logs | `tools/bench_log.py u2`, `tools/restore_log.py` | Re-run read-only on the saved Stage A captures; exit `0` each. |
| Production upload | `tools/bench.sh flash-main PORT` | Subprocess with inherited terminal; `bench.sh` asks for `UPLOAD` itself. |
| Capture | `tools/serial_capture.py --port --out --seconds` | Subprocess, a new file each time. |
| Analysis | `tools/restore_log.py` (servo-off boot checks), `tools/bench_log.py u3` (cumulative) | Analyzer exit recorded separately from capture and runner exits. |
| Packet | `tools/u3_packet.py` | Command line printed at the end, never run. |
| Journal, lock, interruption, child handling, port validation, hashing | `tools/bench_runner.py` | Shared with the Stage A runner. |

## Entry and what the session assumes

Runner commands:

```text
python3 tools/stage_b_run.py --run-dir NEW --u2-log FILE --restore-log FILE
python3 tools/stage_b_run.py --resume DIR
python3 tools/stage_b_run.py --run-dir NEW --u2-log FILE --restore-log FILE --dry-run
python3 tools/stage_b_run.py --resume DIR --dry-run
```

`--run-dir` is a new directory outside the checkout. `--u2-log` and
`--restore-log` are saved Stage A captures (regular files, no symlinks). There is
no `--port`, no `--confirm`, no `--yes` and no other way to answer a prompt.
`--segment-seconds N` takes whole seconds from 1 to 60, default 30.

**Wiring is finished and remotely reviewed before the session starts.** The
runner covers no rewiring. If any wire changes after the photo review, stop,
get a new review and start a new run. The runner makes the operator re-inspect
the bench against the reviewed photo instead of trusting the earlier state.

Without a TTY on stdin and stdout the runner exits `2` before any step.

## Gates

A **gate** is a typed word the operator enters after doing something physical.
Enter or any other text leaves it unconfirmed; the run exits `1` with nothing
further started. No gate is satisfied by a flag, environment variable, file or
a previous session. Each prints its checklist text first.

| Gate word | Typed after | Maps to checklist flag |
|---|---|---|
| `u2-pass` | Reading the U2 record and photos | `--u2-pass` |
| `production-restored` | Confirming `flash-main` finished in Stage A and boot/sleep was seen | `--production-restored` |
| `photo-review` + reference text | The remote reviewer finished with the wiring photo; a nonblank reference (message or link label) is recorded as text | `--photo-review` |
| `power-off` | **USB unplugged and external 5 V disconnected**, all power off | `--power-off-rewiring` (attests that any wiring was done powered off) |
| `resistors`, `button`, `servo-leads`, `common-ground` | Re-inspecting the bench against the reviewed photo | the same-named flags |
| `external-5v-off` | The external 5 V servo supply is OFF while USB is connected | `--external-5v-off` |
| `usb-only` | USB reconnected for board power, nothing else | none; session gate |
| `u3-go` + reference text | The reviewer's explicit instruction to start U3; reference text recorded | none; the wiring guide's "wait for explicit instructions" |
| `servo-power-on` | Switching the external 5 V ON, immediately before taps | none |
| `servo-power-off` | Switching the external 5 V OFF, before any USB unplug and at the end | none |
| `power-down` | USB unplugged and external power disconnected at the end | none |

After the nine flags are gathered the runner runs `stage_b_checklist.py` with
all nine, requires exit `0`, and saves its output as `stage-b-checklist-01.txt`
(new file, never overwritten, hash journaled) for the packet's
`stage_b_checklist` reference. That tool's note that confirmations are operator
reports stays in effect.

The runner also repeats the wiring guide's rule before `servo-power-on`: never
connect external 5 V to ESP32 5V, VIN or 3V3, and never feed the servo from 3.3 V.

### No automatic port or upload confirmation

- **Port**: typed in full after `usb-only`, no default, no environment variable,
  no config, no pick-from-list. `bench.sh ports` output may be shown as
  information only. The same refusals as Stage A apply (empty, `PORT`, leading
  `-`, control characters, surrounding whitespace, nonexistent path).
- It is typed again before the upload; a mismatch is refused.
- Before every capture the path is checked to still exist. Loss is a STOP,
  except at the [power cycle](#step-order), where the operator types the port
  again and the journal records the old and new names.
- **UPLOAD**: the runner shows the command line and hands the terminal to
  `bench.sh`, which asks for `UPLOAD` itself. The runner never writes `UPLOAD`,
  never feeds a child's stdin and never edits the guard.

## Step order

All captures use `serial_capture.py` with a new file under `--run-dir`, named
`u3-<segment>-<attempt>.txt`. One child runs at a time. A capture never starts
during an upload. The runner waits for the previous child and its CLI to exit.
The `boot` and `cycle` captures request an ESP32 auto-reset while the servo
supply is off. Tap captures omit the reset pulse to preserve the alternating
tap sequence.

| Id | Step | Servo 5 V | Done when |
|---|---|---|---|
| b0 | TTY, run dir, lock, journal, commit | off | created |
| b1 | `preflight.py`, `bench.sh doctor`, re-run `bench_log.py u2 U2_LOG` and `restore_log.py RESTORE_LOG` | off | all exit `0`; log hashes journaled |
| b2 | Gates `u2-pass`, `production-restored`, `photo-review`, `power-off`, re-inspection words, `external-5v-off`, `usb-only`; `stage_b_checklist.py` with nine flags; then `u3-go` | off | checklist exit `0`, `u3-go` typed |
| b3 | Port typed | off | accepted |
| b4 | Retype port, `bench.sh flash-main PORT` | off | exit `0`, `upload_done` |
| b5 | Capture `boot` (servo off), `restore_log.py` | off | analyzer `0`, observations completed without a stop |
| b6 | Gate `servo-power-on`; observation "anything moving after switch-on" | **on** | typed, answered |
| b7 | Taps `t1` to `t4`: capture, one tap, cumulative `bench_log.py u3`, observations | on | each capture saved, no STOP |
| b8 | Gate `servo-power-off`; unplug and replug USB; retype port; capture `cycle` (servo off, EN once if no `[boot]`), `restore_log.py` | off | analyzer `0`, observations completed |
| b9 | Gate `servo-power-on`; tap `t5`: capture and observations | on | saved, no STOP |
| b10 | Build `u3-combined-01.txt` from accepted attempts; `bench_log.py u3` | on | exit `0` |
| b11 | Gates `servo-power-off` then `power-down`; final typed notes; summary | off | typed |

`flash-main` repeats the production upload the quickstart lists first. It makes
the 60 s build question moot, since `restore_log.py` cannot tell the builds apart.
The b5 boot check then shows the board boots and sleeps after rewiring with the
servo unpowered. Both are quickstart steps; no criterion is added.

Switching servo power off before the USB cycle (b8) is a precaution against a
floating GPIO14 while the ESP32 is unpowered. The quickstart does not mention it
and does not forbid it. It does not alter the pass lines.

### Bounds

- Every segment is `--segment-seconds` (default 30, at most 60). Total serial
  time over a full run is at most 11 captures (`boot` and `cycle` up to three
  attempts each, plus one each for `t1` to `t5`), so at most 11 minutes at the cap.
- `boot` and `cycle` allow three attempts, as in Stage A, with capture only.
  A retry never repeats a tap.
- **Tap segments allow one attempt.** A tap that happened while the capture was
  not running cannot be repeated without disturbing the alternating `上側`/`下側`
  sequence. An empty, missing or incomplete tap capture leaves the run
  unfinished (exit `1`) and goes to shutdown. Start a new run; its `usb-only`
  step provides the power cycle that restarts the sequence at `上側`.
- Before each tap the runner prints: clear the swing, hands and cables; keep
  fingers away from the horn; tap once for under a second, after the capture is
  running; do not hold the button; if anything looks wrong, switch the external
  5 V off first. The runner never waits for a keypress mid-capture.
- Capture seconds are the suggested procedure, not criteria.

### Combined file

The U3 analysis needs the taps and the post-power-cycle boot in one file.
`bench_log.py u3` is run on `u3-combined-01.txt`: the accepted `boot`, `t1` to
`t4`, `cycle` and `t5` files in that order, concatenated by the runner into a
**new** file (exclusive create, no overwrite, a missing final newline repaired
in the copy only). The accepted attempt for a retryable segment is the first one
whose analyzer exits `0`. Excluded attempts stay in the directory and are
listed in the summary. After each tap, a cumulative copy of the accepted files
so far (`u3-partial-NN.txt`, also a new file) is analyzed the same way, so a
`[lock]` line, repeated boot or reset shows as exit `3` at once. Exit `1` on a
partial is expected and never decides anything. The combined file hides the
unplugged gap, so the result shows serial order only, as the quickstart notes.

## Observations

After each saved segment that allows the run to continue, the operator answers
`yes` or `no`, typed. A `yes` to any of these is a STOP:

- heat, or an unusual smell;
- buzzing, binding or the servo pushing against a stop;
- the horn or anything else moving when no tap was made;
- a press repeating after the button was released;
- the ESP32 resetting during a press.

Recorded without deciding anything: whether the horn went to centre, swung to
one side, held and returned; whether the LED blinked; whether EN was pressed in
the `cycle` segment. After `t1` the operator types which way the first press
turned, viewed from the horn side. After `t5` the operator types whether it was
the same side as `t1`; the log analyzer, not the runner, checks `上側` again.
At the end the operator types the supply used, a photo reference, a video
reference and the board marking. These are free text, recorded as typed, and
printed as a draft for the hand-written packet metadata. The runner writes no
metadata and sets no `synthetic` label.

## Stop conditions

Any of these ends the run as `STOPPED` with exit `3`. No later step runs.

- preflight or doctor findings, or a prerequisite log analyzer exit other than `0`;
- a port that vanishes during the run (outside the permitted replug retype);
- a log analyzer exit `3` on any segment or cumulative file;
- missing or empty capture output for `boot` or `cycle`, an existing capture
  name, capture exit outside `0` and `1`, or exhaustion of the three attempts.
  A missing, empty or incomplete **tap** capture is not a STOP: it is an
  unfinished run, exit `1`, as in the bounds above;
- any `yes` to the observation hazards above;
- a child leaving processes in its group, a changed commit or capture hash,
  or journal corruption.

If the upload returns nonzero the runner records an unknown upload and exits
`1`, with the Stage A rules: no automatic retry, and one explicit
`--allow-reupload b4` on resume with a reason, retyped port and a fresh typed
`UPLOAD`.

On STOP, unknown upload, interruption or any unfinished exit the runner prints,
in this order: **1. switch the external 5 V servo supply OFF. 2. unplug USB.
3. disconnect external power. Then report.** This is the Stage A text, with
the servo supply named first and explicitly because the servo may be mid-press.
The runner then offers one optional, skippable prompt to type `servo-power-off`, so the record
shows the order done. Skipping changes nothing.

`servo_power_pending` is set in the journal when `servo-power-on` is typed and
cleared only by a typed `servo-power-off`. While pending, every recovery and
controlled exit prints `SERVO SUPPLY MAY STILL BE ON - SWITCH IT OFF`, parallel
to Stage A's `restore_pending`. After a hard kill or if the state cannot be
established, treat it as pending.

## Interruption

Same as Stage A: each child runs in its own session with inherited descriptors;
`SIGINT` or `SIGTERM` signals the child group, waits a bounded time, escalates
to `SIGKILL`, records `interrupted`, releases the lock and exits `130`. During
a capture `SIGINT` goes first so the file flushes; the partial file is hashed
and left unanalyzed. The shutdown text above is printed.

## Resume and stop

`--resume DIR` checks the journal, commit and capture hashes. Before taps, the
runner re-runs the saved log analyzers, asks for **every applicable gate again**
(the checklist's resume note) and asks the operator to type the port. If the
port was already recorded, the typed name must match. Once taps have started,
recovery uses the shutdown and analysis paths below.

A journal from an earlier runner version can resume once it contains both
prerequisite log paths. Start a new run if those paths were never recorded.

| Journal state | What resume does |
|---|---|
| Before the first tap (through b6) | Continues from the first undone step. A completed upload is never repeated. An unknown upload follows the rule above. |
| `servo_power_pending` | Prints the warning, then asks the operator to type `servo-power-off` before anything else. |
| Tap in progress (any of `t1` to `t5` started but the sequence not finished) | **Never continues taps.** The physical sequence state is unknown. Offers only the shutdown gates, the final notes and a summary, ending `1`. |
| All taps and `cycle` done, b10 or b11 missing | Re-runs analysis and the summary, and the shutdown gates. No new tap. |
| STOP recorded | Shutdown gates and summary only. |

There is no status command. Once a tap has started, resume cannot add or
repeat any tap in that sequence. A new attempt at the taps needs a new run
directory and all gates again.

## Rehearsal

`--dry-run` mirrors Stage A: it sets `BENCH_DRY_RUN=1` for `bench.sh` children,
runs checks, builds and every gate and port prompt, prints the upload command
instead of uploading, skips serial capture entirely and records rehearsal
events apart. It never claims an upload, a capture or a result. A rehearsal
directory resumes only with `--dry-run`, and a real directory cannot switch to
it. Any set `BENCH_DRY_RUN`, even empty, without `--dry-run` is refused.

## Outputs and exit codes

The runner streams child output and finishes with: steps done, capture names
and SHA-256 hashes, excluded attempts, the checklist file, the typed notes and
the pending warnings. A full real run ends with the suggested line
`python3 tools/u3_packet.py meta.json u3-combined-01.txt` using the actual path,
never run. It states serial evidence only. A rehearsal prints no packet line.

| Exit | Meaning |
|---|---|
| `0` | All steps done, `bench_log.py u3` exit `0`, no hazard answer. Serial evidence only. |
| `1` | Unfinished without STOP: missing gate, incomplete log, unknown upload, or a tap capture that is empty, missing or incomplete (shutdown gates still run). |
| `2` | Refused: no TTY, existing `--run-dir`, invalid port, bad `--segment-seconds`, missing input log, `BENCH_DRY_RUN` without `--dry-run`, or a checker or analyzer exit `2`. |
| `3` | STOPPED. |
| `130` | Interrupted. |

## Synthetic test plan

Run `PATH=/usr/bin:/bin python3 tools/test_stage_b_run.py` for the b0–b11,
resume and dry-run tests. They use a temporary checkout, a fake home with a
stub `arduino-cli`, canned serial data, saved synthetic logs and a
pseudo-terminal.

For the full runner, in the Stage A style: temporary
checkout, fake `HOME`, a plain file or FIFO as the port, a stub `arduino-cli`
first on `PATH`, operator input through a pseudo-terminal, canned serial data
fed to the real `serial_capture.py` and analyzers. All tool tests, including
this one, run with `PATH=/usr/bin:/bin`. Synthetic data never establishes a
physical result, and the tests open no real port and flash nothing.

| Test | Asserts |
|---|---|
| No TTY | Piped stdin or stdout exits `2`, stub never called. |
| Prerequisites | Missing or symlinked log, `bench_log.py u2` or `restore_log.py` exit `1` or `3` on the inputs, or a preflight finding: no gate prompt. An invalid input path or a preflight finding prevents doctor from running. |
| Gates typed | For each gate word, Enter or a wrong word exits `1` and starts nothing later; no flag, env or file answers one. Wording equals `stage_b_checklist.ITEMS`. |
| Checklist reuse | `stage_b_checklist.py` runs with exactly nine flags, exit `0`, its output saved once and hashed. An unconfirmed gate prevents the checklist from running. A checklist exit `2` refuses the run before `u3-go`. |
| Power order | No `servo-power-on` before the upload, the boot check and `u3-go`; `servo-power-off` is required before the USB-cycle prompt; `power-down` after it at the end. |
| No auto port | No default or env port; invalid names refused; retype mismatch refused; a renamed port at replug needs a typed new name and is journaled. |
| Upload guard | The stub upload sees a TTY and only the test's pty input writes `UPLOAD`; a source scan finds no `UPLOAD` literal sent to a child; no upload during a capture. |
| Bounds | Seconds above 60 refused; `serial_capture.py` gets the capped value; fourth attempt for `boot` or `cycle` refused; a second attempt for any tap segment refused; names never repeat or overwrite. |
| Taps | One child at a time; capture is not running while the operator is asked a question; an empty, missing or incomplete tap capture exits `1` and goes to shutdown, never retried and never `STOPPED`; an empty or missing `boot`/`cycle` capture is still STOP `3` once attempts are exhausted or the name exists. |
| Combined file | Order and content equal the accepted attempts; exclusive create; excluded attempts listed; originals unchanged; a missing final newline repaired only in the copy. |
| Happy path | Canned logs give analyzer exits `0`, runner exit `0`, hashes listed, packet line printed not run, text says serial evidence only. |
| STOP from log | `[lock]` line, repeated `[boot]` or ROM reset in a segment or partial gives exit `3` and the ordered shutdown text. |
| Observation stop | `yes` to each hazard gives exit `3`; `no` answers and the record-only answers never stop. |
| Interrupt | `SIGINT` and `SIGTERM` mid-capture and mid-upload leave no child; exit `130`; servo pending warning printed. |
| Servo pending | Set at `servo-power-on`, cleared only by `servo-power-off`; kept after kill and shown on resume. |
| Resume, before taps | All gates and the port asked again; completed upload not repeated; unknown upload makes no automatic call; re-upload needs flag, reason, retype and `UPLOAD`, once. |
| Resume, during taps | Never offers a tap or a tap capture; only shutdown, notes and summary; exit `1`. |
| Resume integrity | Changed capture hash, changed `HEAD` or a torn non-final journal line stops; a torn last line is reported and ignored. |
| Dry run | No `monitor` or capture, journal marks rehearsal, no packet line; resuming as real refused; bare `BENCH_DRY_RUN` refused. |
| No side effects | Tracked sources, tools, `docs/` and the evidence index unchanged; no network or install; nothing written outside the run directory except temporary build files and stub logs. |

Passing these tests shows the runner's behavior against made-up files. It does
not show that any wiring, servo, supply or board is right, and it changes no
pass or stop criteria. The test file is listed in `firmware/README.md` and
`docs/BENCH_TOOLS.md`.

## Open points (decided here unless the maintainer objects)

- Re-uploading production in b4 stays mandatory, as in the quickstart.
- Servo power off during the USB cycle is a precaution, not a criterion.
- Partial files only feed STOP detection; the runner parses no analyzer text.
- The tap prompt tells the operator to wait about 3 s after launch because
  `serial_capture.py` has no capture-ready message for taps.
