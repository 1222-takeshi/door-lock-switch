# Stage A runner - design (Issue #170)

**Implemented through s1** (Issues #174 and #176). Run
`python3 tools/stage_a_run.py --run-dir NEW` in a terminal. After the four
typed confirmations and a typed existing port, the runner calls the checklist
(s0), then `bench.sh doctor` and `bench.sh u1` (s1) in order. It displays
their output and journals each command and result. The port is checked by
name only. A successful s1 still ends unfinished (exit `1`).

Upload, capture, analysis, observations, commit journaling and recovery are
proposed work. The current runner refuses a set `BENCH_DRY_RUN` environment
variable. See the [bench tools index](BENCH_TOOLS.md) for the standalone
tools and the [Stage A wiring guide](BENCH_WIRING.md#a--connect-first-u2)
for the bench procedure.

## Goals and non-goals

- One script runs the fixed U2 order: preflight, confirmations, toolchain
  check, temporary 60 s upload, bounded capture, `bench_log.py u2`,
  `flash-main`, bounded capture, `restore_log.py`.
- It never decides that anything is true. The photos, board identity, wiring,
  port and every physical observation come from the person at the bench,
  typed in; the log result is serial evidence only.
- It never uploads on its own authority and never repeats an upload blindly.
- Not in scope: Stage B or U3 onward, any lock-side work, selecting a port,
  writing packet metadata, or touching the evidence index.

## What it reuses

| Need | Existing tool | Used as |
|---|---|---|
| Repo, files, toolchain findings | `tools/stage_a_checklist.py` (loads `preflight.py`) | Exit `0` required before s1. Pass this session's four `--confirm` values and `--port NAME`. The checklist treats the port as text. |
| Build check | `tools/bench.sh doctor`, `tools/bench.sh u1` | Subprocess; no hardware. |
| Upload and its typed `UPLOAD` | `tools/bench.sh u2 PORT`, `tools/bench.sh flash-main PORT` | Subprocess that owns the terminal (see below). |
| Capture | `tools/serial_capture.py --port --out --seconds` | Subprocess, new file each time. |
| Analysis | `tools/bench_log.py u2`, `tools/restore_log.py` | Record the analyzer exit separately from the capture and runner exits. |
| Packet | `tools/u2_packet.py` | Command line printed at the end, never run. |

## Run directory and journal

`--run-dir NEW` creates a new directory and never reuses or cleans an existing
one. Keep it outside the checkout to avoid a dirty tree in preflight.

- `journal.jsonl`: append-only, one JSON object per line, flushed and
  `fsync`ed **before** each child process starts and after it ends. Fields:
  sequence number, host time, step id and event. The current runner records
  `child_started` with the argument list, `child_done` with the exit status
  or `child_launch_failed` with the launch error, and `step_done` for
  each completed step. Future capture records also include the planned path
  and the saved file's SHA-256. Future resume will report and ignore only a
  torn final record. Appending directly to a torn line would corrupt the next
  record too.
- `run.lock`: created with exclusive create, holds the PID. It excludes other
  runners in this directory only. Other runs and standalone tools can still
  use the same port. Close other monitors before starting. A lock whose
  PID is gone is removed only after the operator confirms nothing else is
  using the port.
- Captures: `u2-capture-01.txt`, `restore-capture-01.txt`, then `-02`, `-03`
  at most. Files are written only by `serial_capture.py` and never edited.
- The journal records the commit at start. Resume refuses if `HEAD` differs.

The journal is the runner's own bookkeeping. It is not an evidence index entry
and carries no pass, fail or synthetic label; only `evidence_hash.py` ever
adds pins to an index.

## Confirmations, port and the typed words

All are prompts on a terminal. If stdin or stdout is not a TTY the runner
exits `2` before any step. This rejects direct pipes. A wrapper can still
drive a pseudo-terminal. `bench.sh` itself reads stdin without a TTY check.

1. **Four confirmations**, in this order, each answered by typing the item
   name (`photo`, `board`, `gpio35-gnd`, `no-servo`) after the checklist
   text is shown; Enter or anything else leaves it unconfirmed. Wording is the
   `CONFIRMATIONS` text of `stage_a_checklist.py`. Nothing is read back from a
   previous session.
2. **Port**: no default, no environment variable, no config file, no
   `--port` flag, no pick-from-list. `bench.sh ports` and preflight
   candidates may be shown as information. The operator types the full name.
   It is refused if it is empty, `PORT`, starts with `-`, has control
   characters, or does not exist. Before every upload the operator types it
   again and it must match; a replug that renamed the device ends in a refusal.
3. **UPLOAD**: the runner shows the exact command line (port, `FQBN`, which
   build) and hands the terminal to `tools/bench.sh`, which asks for `UPLOAD`
   itself. The runner never writes `UPLOAD`, never feeds a child's stdin
   (`stdin` is inherited, not a pipe) and never edits `bench.sh`'s guard.
   `BENCH_DRY_RUN` set in the environment is refused unless `--dry-run` is
   given; with `--dry-run` the runner sets it to `1`, journals the run as a
   rehearsal, and that run directory can never be resumed as a real run.
   A dry-run upload can exit `0` without flashing. `serial_capture.py` ignores
   `BENCH_DRY_RUN` and would still start a monitor if invoked.

After each capture ask for `yes` or `no` on heat or smell, buzzing, anything
moving and LED seen blinking 1-3 times. For U2 ask separately for the
interval measured by the operator if they timed it. Answers are
journaled as reported. Any stop sign answered `yes` is a stop (below).

## Step order and states

| Id | Step | Done when |
|---|---|---|
| s0 | Preflight via `stage_a_checklist.py` | exit `0` with this session's confirmations |
| s1 | `bench.sh doctor`, `bench.sh u1` | both exit `0` |
| s2 | `bench.sh u2 PORT` | exit `0` and the journal has `upload_done` |
| s3 | Capture `--seconds 180`, then `bench_log.py u2` | analyzer exit `0` |
| s4 | `bench.sh flash-main PORT` | exit `0` and the journal has `upload_done` |
| s5 | Capture `--seconds 30`, then `restore_log.py` | analyzer exit `0` |

The seconds are the quickstart's suggested procedure, not criteria. They are
constants in the runner. The operator may shorten them but not extend them, and
the runner's ceiling is 600 s, below `serial_capture.py`'s 3600 s limit. One
capture runs at a time. The runner must wait for the previous child and its
CLI to exit before starting another capture or upload. Before s3 the runner
prints that the EN/reset button may be pressed once after the capture starts.

Set `restore_pending` with the journaled s2 `upload_started` before launch,
or on entry to a restore-only run. Clear it only after both a recorded
successful real s4 upload and s5 analyzer exit `0`. Both builds print the
same boot and sleep lines. While pending, print
`BOARD MAY STILL CARRY THE 60 s BUILD` on controlled exits and on recovery.

## Stop conditions

Any of these ends the run as `STOPPED` with exit `3`. No later step runs in
that session. The first condition applies to the current runner.

- preflight findings, a port that vanishes during the run, or a failed s1 check;
- `bench_log.py u2` or `restore_log.py` exit `3` (STOP: unexpected `[lock]`,
  repeated `[boot]`, reset or brownout, a `[timer]` after the restore);
- no output at all, `serial_capture.py` exit `2`, or three early or
  incomplete captures for one step;
- an observation answered `yes` for heat, smell, buzzing or motion;
- a resume whose commit, file hashes or journal fail the checks below.

An s2 or s4 command returning nonzero also ends the session. Record an
**unknown upload** (exit `1`) so the resume rules below apply. Cancellation,
build failure and upload failure can all return `1` from `bench.sh`.

On STOP or an unknown upload the runner tells the operator to switch off
any servo power, unplug USB, disconnect external power and report. After
`STOPPED`, only `--restore-only` can run further steps, after re-inspection
and fresh confirmations. The same integrity checks still apply.

## Interruption and resume

`--resume DIR` reads the journal and rebuilds state. Resume starts from zero
trust in the bench: **all four confirmations and the port are asked again**,
as the checklists already require after power loss, replug, port change or
session restart. Rerun s0. Recheck saved hashes and rerun the analyzers
read-only. Reconstruct each attempt from its start and result, even if
`interrupted` follows. An observation can reveal a STOP but cannot establish
upload success, advance the sequence or clear `restore_pending`.

| Journal state | What resume does |
|---|---|
| `step_done` | Skips the completed step except s0. A changed capture hash is a STOP. |
| `upload_started`, no end (killed, power loss, Ctrl-C) | **Upload outcome unknown.** No automatic upload. Offers an observation capture under s3 or s5 limits, or an explicit re-upload (below). |
| `upload_done`, exit `0` | Upload is not repeated, ever, within this run. Continues at the capture. |
| `upload_done`, exit nonzero | Outcome unknown. Same options as for `upload_started` without a result. |
| `capture_started`, no end | Keeps any partial file, journals `capture_abandoned` and consumes the name even if no file was created. |
| `capture_done`, early (`1`) | Counts toward the three-capture limit. Analyze the saved file. It can still be complete, incomplete or show a STOP. |
| `STOPPED` | Only `status` and `--restore-only`. |

**Explicit re-upload** needs all of: `--allow-reupload s2` (or `s4`) on the
command line, a typed reason (journaled), the full confirmations and typed
port of this session, and the typed `UPLOAD` at `bench.sh`'s own prompt. It
is allowed once per step per run. Count it at `upload_started` so an
interruption cannot reset that limit. More needs a new run directory.

For s0 and s1, each child runs in its own session. On `SIGINT` or `SIGTERM`
the runner signals the process group, including descendants in that group.
It gives the group a bounded grace period and escalates through `SIGTERM`
and `SIGKILL` as needed, even if the direct child exits first. It records
the child result and `interrupted`, releases `run.lock` and exits `130`.

Future upload steps must preserve foreground TTY access for the prompt.
After `mk_tmp`, `bench.sh` traps these signals to exit `130` and clean up
temporary files, without forwarding them to the CLI. In
`serial_capture.py`, `SIGINT` during capture normally runs the monitor
cleanup in `finally`. Default `SIGTERM` bypasses it. Verify cleanup before
reusing the port and print any pending restore warning on a handled
interrupt. After `SIGKILL` or power loss only previously persisted events
are available.

`--restore-only` skips s2 and s3 and runs s4 and s5 for a board that may carry
the 60 s build. It follows the same prompts, port rules and upload rules.

## Outputs and exit codes

The runner prints each child's output as it is, then a closing summary: steps
done, unknown or stopped, capture file names and hashes. When both logs are
available, suggest `python3 tools/u2_packet.py meta.json U2_LOG RESTORE_LOG`
using the actual capture paths, including any retries.
Metadata, photos and the `synthetic` flag are the operator's, written by hand.
Stage B waits for remote review, as in the wiring guide.

| Exit | Meaning |
|---|---|
| `0` | Requested steps complete (s0-s5, skipping s2-s3 for restore-only). A rehearsal establishes no upload or restore. Serial evidence only. |
| `1` | Unfinished without STOP, including incomplete analysis, unknown upload or a missing confirmation. |
| `2` | Refused or invalid, including no TTY, invalid port input, existing `--run-dir`, missing executable, `BENCH_DRY_RUN` without `--dry-run`, or checklist/analyzer exit `2`. |
| `3` | STOPPED. |
| `130` | Interrupted. |

## Synthetic test plan

Run `PATH=/usr/bin:/bin python3 tools/test_stage_a_run.py`. The tests use a
temporary checkout, fake `HOME`, a plain file or FIFO as the port, and a
stub `arduino-cli` first on the test child's `PATH`. They drive operator
input via a pseudo-terminal and check the TTY guard, confirmations, port
validation, journal and lock, child order, failure and refusal exits, and
signal cleanup of a grandchild that ignores `SIGINT` and `SIGTERM`.

The following cases cover the full design, including proposed steps.

| Test | Asserts |
|---|---|
| No TTY | Piped stdin or stdout: exit `2`, stub never called, no run directory content beyond a refusal. |
| Confirmations typed | Enter or a wrong word leaves an item unconfirmed; exit `1`, no `bench.sh` call. Each of the four is needed. |
| No auto port | No `--port` flag, `PORT` env or single candidate in `/dev` selects anything; `PORT`, `-x`, empty, control characters and a missing path are refused; retype mismatch is refused. |
| Upload guard | The stub `bench.sh` child sees a TTY on stdin (not a pipe); only the test's pty input writes `UPLOAD`; a source scan finds no `UPLOAD` literal sent to a child; typing anything else cancels with no stub `upload` call. |
| Dry run | `BENCH_DRY_RUN=1` without `--dry-run` refused; with it, no stub `upload`, journal marks a rehearsal, resuming it as real is refused. |
| Bounded captures | Seconds above the step cap or 600 are refused; `serial_capture.py` is called with the capped value; a fourth capture for a step is refused; file names never repeat; an existing name is never overwritten. |
| One at a time | A held `run.lock` blocks a second runner in that directory. A stale lock needs confirmation. Capture never starts during an upload. |
| Order | In a normal run s3 needs s2 success, s4 needs s3 completion and s5 needs s4 success. Observation alone never advances a step. |
| Happy path | Canned U2 and restore captures give analyzer exits `0`, runner exit `0`, summary lists hashes and the packet command, and states serial evidence only. |
| STOP from log | An unexpected `[lock]` line, a repeated `[boot]` or a `[timer]` after the restore gives exit `3`, the unplug text, and no later step. |
| Observation stop | `yes` to heat, smell, buzzing or motion gives exit `3`. |
| Interrupt | `SIGINT` and `SIGTERM` mid-capture and mid-upload leave no child or stub CLI running. Check `interrupted`, exit `130` and any pending warning. |
| Resume, unknown upload | After `upload_started` without a result or a nonzero `upload_done`, resume asks all confirmations again, makes no automatic `upload` call and offers observation or explicit re-upload. |
| Resume, finished upload | Journal with `upload_done` `0`: resume skips to capture and never calls `upload` for that step. |
| Re-upload gate | Needs flag, reason, fresh confirmations and typed `UPLOAD`; a second re-upload for a step is refused. |
| Resume integrity | Changed capture hash, changed `HEAD` or a torn journal line other than the last: STOP; a torn last line is ignored and reported. |
| Restore pending | After s2 starts, check the warning on handled exits and on resume after a hard kill. Neither s4 alone nor an observation clears it. |
| No side effects | Tool files, tracked sources and `docs/` unchanged. Runner records stay in the run directory. Allow temporary build files and stub logs. No network or install. |

Passing these tests shows the runner's behavior against made-up files. It
does not show that any board, port or upload worked, and it changes no pass or
stop criteria in the quickstart.

## Open points for the implementation Issue

- `bench.sh` exits `1` both for a cancelled prompt and for a failed upload, so
  the runner must treat every nonzero upload exit as unknown. A distinct exit
  code for "cancelled, nothing uploaded" would remove one needless
  observation step but changes the guard tested in `test_bench_upload_guard.py`;
  decide separately.
- Whether to also tee the child output into the run directory; the captures
  already hold the serial side.
