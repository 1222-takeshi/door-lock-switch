# Stage A runner

The runner supports new runs and recovery through s5 (Issues #174, #176,
#178 and #180, following the design in #170 and #172). By default it includes
**real firmware uploads**.
Follow the [Stage A wiring guide](BENCH_WIRING.md#a--connect-first-u2)
and close other monitors before starting in a terminal.

```sh
python3 tools/stage_a_run.py --run-dir NEW
```

Use a new directory outside the checkout. Optional `--u2-seconds N` and
`--restore-seconds N` accept whole seconds from 1 to 180 and 1 to 30,
respectively. Each defaults to its maximum. A short capture can miss
required events.

For a rehearsal, add `--dry-run` from the start. For recovery, first
verify that the previous processes are gone and re-inspect the bench.
Choose one command for the situation.

| Situation | Command |
|---|---|
| Continue a real run | `python3 tools/stage_a_run.py --resume DIR` |
| Recover production only in that run | `python3 tools/stage_a_run.py --resume DIR --restore-only` |
| Start a separate production restore | `python3 tools/stage_a_run.py --run-dir NEW --restore-only` |
| Rehearse without flashing or monitoring | `python3 tools/stage_a_run.py --run-dir NEW --dry-run` |

See [recovery](#recovery) before requesting a retry. There is no status
command. The [bench tools index](BENCH_TOOLS.md) lists the standalone tools.

## Stage A readiness results

See the [Stage A readiness results in the session runbook](SESSION_RUNBOOK.md#stage-a-readiness-results)
for the #496 verification (this runner and the bench helper against the current
firmware behaviour, no mismatch found, full suite passed) and the #497 log
contract checks (`tools/test_log_contract.py`). These are host-side results only.

## Goals and non-goals

- One script runs the fixed U2 order: confirmations, port, preflight, toolchain
  check, temporary 60 s upload, bounded capture, `bench_log.py u2`,
  `flash-main`, bounded capture, `restore_log.py`.
- It never decides that anything is true. The photos, board identity, wiring,
  port and every physical observation come from the person at the bench,
  typed in; the log result is serial evidence only.
- It never uploads on its own authority and never repeats an upload blindly.
- Not in scope: Stage B or U3 onward (see the [Stage B runner design](STAGE_B_RUNNER.md)), any lock-side work, selecting a port,
  writing packet metadata, or touching the evidence index.

## What it reuses

| Need | Existing tool | Used as |
|---|---|---|
| Repo, files, toolchain findings | `tools/stage_a_checklist.py` (loads `preflight.py`) | Exit `0` required before s1. Pass this session's four `--confirm` values and `--port NAME`. The checklist treats the port as text. |
| Build check | `tools/bench.sh doctor`, `tools/bench.sh u1` | Subprocess; no hardware. |
| Upload and its typed `UPLOAD` | `tools/bench.sh u2 PORT`, `tools/bench.sh flash-main PORT` | Subprocess with inherited terminal input. |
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
  each completed step. `upload_started` and `upload_done` track uploads.
  `capture_started` records the attempt, duration and planned path.
  `capture_done` records the capture exit and SHA-256 of a saved log,
  including early EOF. `analysis_done` records the separate analyzer exit.
  Observations and retry answers refer to the capture path.
  The first record includes the full Git commit, dry-run mode and
  restore-only mode. Records have sequential numbers and chained SHA-256
  checksums. Resume refuses older journals without this information.
  These checks detect accidental edits and gaps. They cannot authenticate
  a journal or detect removal of a whole suffix. Keep the directory intact.
- Resume reports and truncates only an incomplete, unterminated JSON tail
  after valid records. If just the final newline is missing, it preserves
  the verified record and adds the newline. A malformed terminated line,
  bad sequence or bad checksum stops recovery.
- `run.lock`: created with exclusive create, holds the PID. It excludes other
  runners in this directory only. Other runs and standalone tools can still
  use the same port. The runner releases its lock on controlled exits.
  A directory lock also serializes recovery and stays open in direct
  children. A live or unverifiable PID, invalid lock or changed owner
  blocks takeover. For a dead PID, confirm with `yes` only after checking
  that nothing else is using the port. The runner rechecks the lock and
  PID before removal.
- Captures: `u2-capture-01.txt`, `restore-capture-01.txt`, then `-02`, `-03`
  at most. Files are written only by `serial_capture.py` and never edited.
- Keep the original directory path and checkout commit. Recovery verifies
  `HEAD` and saved SHA-256 values before continuing. A missing, changed
  or symlinked saved capture stops recovery.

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
   characters or surrounding whitespace, or does not exist. Before every
   upload the operator types it again. A mismatch is refused. Loss of the
   original port at a check is a STOP. The runner checks the path only
   and cannot detect a different board at the same path.
3. **UPLOAD**: the runner shows the exact command line (port, `FQBN`, which
   build) and hands the terminal to `tools/bench.sh`, which asks for `UPLOAD`
   itself. The runner never writes `UPLOAD`, never feeds a child's stdin
   (`stdin` is inherited, not a pipe) and never edits `bench.sh`'s guard.

After each capture that allows the run to continue, answer `yes` or `no`
for heat or smell, buzzing, anything moving and whether the LED blinked
1-3 times. A reported hazard stops the run immediately. LED activity is
recorded without deciding the result. For U2, type the measured interval or
press Enter if you did not time it. The runner records answers as typed.
Missing or invalid yes/no observations leave the run unfinished.

## Step order and states

| Id | Step | Done when |
|---|---|---|
| s0 | Preflight via `stage_a_checklist.py` | exit `0` with this session's confirmations |
| s1 | `bench.sh doctor`, `bench.sh u1` | both exit `0` |
| s2 | `bench.sh u2 PORT` | exit `0` and the journal has `upload_done` |
| s3 | Capture `--seconds 180`, then `bench_log.py u2` | analyzer exit `0` and observations completed without a stop |
| s4 | `bench.sh flash-main PORT` | exit `0` and the journal has `upload_done` |
| s5 | Capture `--seconds 30`, then `restore_log.py` | analyzer exit `0` and observations completed without a stop |

The seconds are the quickstart's suggested procedure, not criteria. They are
constants in the runner. The operator may shorten them but not extend them, and
the runner's ceiling is 600 s, below `serial_capture.py`'s 3600 s limit. One
capture runs at a time. The runner must wait for the previous child and its
CLI to exit before starting another capture or upload. Both s3 and s5 ask
the capture tool to auto-reset the ESP32 after opening the port. If the tool
reports that auto-reset failed, press EN/reset once after the capture starts.

A nonempty capture with exit `0` or early EOF (`1`) goes to the analyzer.
An early log can still be complete or show a STOP. After incomplete analysis
and observations, type `yes` to retry the capture only. Declining leaves
the run unfinished. Each step allows three captures total, including early
ones. A third incomplete log stops the run immediately, without further prompts.

The runner sets `restore_pending` in the s2 `upload_started` record before
launch or on entry to restore-only. It clears the flag only after a recorded
successful real s4 upload, s5 analyzer exit `0` and completion of the
observations without a stop.
Both builds print the same boot and sleep lines. While pending, the runner
prints `BOARD MAY STILL CARRY THE 60 s BUILD` on recovery and controlled
exits. If recovery cannot establish the state, treat the board as pending.

## Stop conditions

Any of these ends the run as `STOPPED` with exit `3`. No later step runs in
that session.

- preflight findings, a port that vanishes during the run, or a failed s1 check;
- `bench_log.py u2` or `restore_log.py` exit `3` (STOP: unexpected `[lock]`,
  repeated `[boot]`, reset or brownout, a `[timer]` after the restore);
- missing or empty capture output, an existing capture name, capture exit
  outside `0` and `1`, or exhaustion of the three attempts;
- an observation answered `yes` for heat, smell, buzzing or motion;
- a child leaving processes in its group after it exits;
- a changed commit, capture hash or analyzer result, or journal corruption.

If s2 or s4 returns nonzero, the runner records an **unknown upload**
and exits `1`. Cancellation, build failure and upload failure can all
return `1` from `bench.sh`.

On STOP or an unknown upload the runner tells the operator to switch off
any servo power, unplug USB, disconnect external power and report.
There is no automatic retry or restore.

## Interruption

Each child runs in a separate session with inherited terminal descriptors.
The runner stays in the terminal's foreground group and leaves input to
`bench.sh` during uploads. On `SIGINT` or `SIGTERM` the runner signals the
child group, including the CLI, waits a bounded time and escalates to
`SIGKILL` if necessary. It records the child result and `interrupted`,
releases the lock and exits `130`. During capture, even for `SIGTERM`,
the runner sends `SIGINT` first to give the capture tool time to flush.
`capture_interrupted` records the path and any partial file's SHA-256.
The runner leaves that file unanalyzed. After `SIGKILL` or power loss only
previously persisted events are available. Verify cleanup before reusing
the port.

## Recovery

`--resume DIR` reconstructs attempts from the journal, including events before
an interruption. **Re-inspect the bench, type all four confirmations and
enter the port again.** The port may have changed. The runner repeats s0
and skips completed build checks. It reruns the appropriate analyzer on
each nonempty saved capture, including partial files, without editing them.
A new STOP ends the session. A previously recorded STOP still allows
restore-only after re-inspection if the integrity checks hold.

| Journal state | What resume does |
|---|---|
| `step_done` | Skips the completed step except s0. |
| `upload_started` without `upload_done`, or nonzero upload exit | Treats the outcome as unknown. Offers an observation capture or an explicit retry in a separate invocation. |
| `upload_done` with exit `0` | Never repeats that upload, even if the following `step_done` is missing. |
| `capture_started` without a result | Keeps any partial file, records `capture_abandoned` and consumes the name even if no file exists. |
| `capture_interrupted` | Checks any saved partial file. As with an abandoned attempt, it cannot complete the step. |
| `capture_done` with exit `0` or early EOF (`1`) | Analyzes the file and resumes outstanding observations or the retry decision. |
| STOP | Only `--restore-only` can proceed. A hazardous capture cannot be reused to complete s5. |

An observation capture uses one of the same three attempts for s3 or s5.
It can reveal a STOP. Even a complete sequence leaves the upload unknown,
the step unfinished and the restore warning in effect. A successful
re-upload needs a fresh capture.

For an **unknown** upload only, add `--allow-reupload s2` or
`--allow-reupload s4` to the resume command. Type a nonblank reason,
retype this session's port and answer the usual `bench.sh` prompt yourself.
The runner records the reason at `upload_started`. That record consumes
the one retry for that step even if the prompt is cancelled, the build
fails or the process is killed. A wrong step, a successful upload or
an exhausted retry budget cannot authorize another upload.

`--restore-only` skips the temporary upload and new U2 captures. It runs
the same confirmations, checks and upload rules for production. Keep
`--restore-only` on subsequent resumes of that directory. A successful s4
is never repeated. No packet command is suggested for restore-only.

## Rehearsal

Any set `BENCH_DRY_RUN`, even an empty value, requires `--dry-run`.
The runner sets it to `1` for rehearsal children. Checks and builds still
run and the existing port, retype and `UPLOAD` prompts still apply.
The runner records rehearsal events separately, skips serial capture
entirely and never claims a real upload, restore or serial result.
`serial_capture.py` itself ignores this variable. A rehearsal directory
can only resume with `--dry-run` and a real directory cannot switch to it.
A restore-only rehearsal leaves the pending warning in effect.

## Outputs and exit codes

The runner streams child output, reports any stops or unknown uploads and
lists completed steps, capture file names and hashes. On completion of a full real run, it
suggests `python3 tools/u2_packet.py meta.json U2_LOG RESTORE_LOG` using
the actual capture paths, including any retries.
Metadata, photos and the `synthetic` flag are the operator's, written by hand.
Stage B waits for remote review, as in the wiring guide.

| Exit | Meaning |
|---|---|
| `0` | Requested sequence complete. Real runs provide serial evidence only. A rehearsal establishes no upload or restore. |
| `1` | Unfinished without STOP, including incomplete analysis, unknown upload or a missing confirmation. |
| `2` | Refused or invalid, including no TTY, invalid port input, existing `--run-dir`, missing executable, `BENCH_DRY_RUN` without `--dry-run`, or checklist/analyzer exit `2`. |
| `3` | STOPPED. |
| `130` | Interrupted. |

## Synthetic test plan

Run `PATH=/usr/bin:/bin python3 tools/test_stage_a_run.py`. The tests use a
temporary checkout, fake `HOME`, a plain file or FIFO as the port, and a
stub `arduino-cli` first on the test child's `PATH`. They drive operator
input via a pseudo-terminal and check the TTY guard, confirmations, port
validation, journal and lock, child order, uploads, real capture and analyzer
scripts with canned serial data, retries, observations, hashes, exits and
signal cleanup of a grandchild that ignores `SIGINT` and `SIGTERM`.

The tests cover these cases.

| Test | Asserts |
|---|---|
| No TTY | Piped stdin or stdout: exit `2`, stub never called, no run directory content beyond a refusal. |
| Confirmations typed | Enter or a wrong word leaves an item unconfirmed; exit `1`, no `bench.sh` call. Each of the four is needed. |
| No auto port | No `--port` flag, `PORT` env or single candidate in `/dev` selects anything; `PORT`, `-x`, empty, control characters and a missing path are refused; retype mismatch is refused. |
| Upload guard | The real `bench.sh` inherits the test terminal and the stub upload sees a TTY on stdin; only the test's pty input writes `UPLOAD`; a source scan finds no `UPLOAD` literal sent to a child; typing anything else cancels with no stub `upload` call. |
| Dry run | `BENCH_DRY_RUN=1` without `--dry-run` refused; with it, no stub `upload` or `monitor`, journal marks a rehearsal, resuming it as real is refused. |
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
