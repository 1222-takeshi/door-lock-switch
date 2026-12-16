# Stage A runner - design (Issue #170)

**Design only. No such tool exists yet.** This page proposes
`tools/stage_a_run.py`, a script that walks the owner through
[Stage A (U2)](BENCH_WIRING.md#a--connect-first-u2) by calling the tools that
already exist. It adds no pass criterion, changes no firmware, workflow or
CAD, and needs no hardware to design or test. Existing tools keep their
behavior; the [bench tools index](BENCH_TOOLS.md) lists them.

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
| Repo, files, toolchain findings | `tools/stage_a_checklist.py` (loads `preflight.py`) | Subprocess; exit `0` required before anything else. Its `--confirm` flags are passed only for values the operator typed in this session. |
| Build check | `tools/bench.sh doctor`, `tools/bench.sh u1` | Subprocess; no hardware. |
| Upload and its typed `UPLOAD` | `tools/bench.sh u2 PORT`, `tools/bench.sh flash-main PORT` | Subprocess that owns the terminal (see below). |
| Capture | `tools/serial_capture.py --port --out --seconds` | Subprocess, new file each time. |
| Analysis | `tools/bench_log.py u2`, `tools/restore_log.py` | Subprocess on the saved file; exits `0`, `1`, `2`, `3` kept as they are. |
| Packet | `tools/u2_packet.py` | Command line printed at the end, never run. |

## Run directory and journal

`--run-dir NEW` makes a new directory (refused if it exists; never reused or
cleaned). Put it outside the checkout, or preflight reports a dirty tree.

- `journal.jsonl`: append-only, one JSON object per line, flushed and
  `fsync`ed **before** each child process starts and after it ends. Fields:
  sequence number, host time, step id, event, and for children the command
  line, exit code and capture file name with its SHA-256. A torn last line
  is ignored and reported.
- `run.lock`: created with exclusive create, holds the PID. A second runner,
  or a second capture or upload, cannot start while it is held. A lock whose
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
exits `2` before any step, so a pipe, `yes` or a wrapper script cannot answer.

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

Physical observations are asked after each capture, typed as `yes` or `no`:
heat or smell, buzzing, anything moving, LED seen blinking 1-3 times, and
(for U2) the interval measured by the operator if they timed it. Answers are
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
capture runs at a time and only after the previous child has exited. A capture
never overlaps an upload and no monitor is left open. Before s3 the runner
prints that the EN/reset button may be pressed once after the capture starts.

`restore_pending` is set the moment s2 starts and cleared only by s5 exit `0`.
The 60 s build prints the same boot and sleep lines as production, so the
logs cannot show which build is loaded; s4 having finished is what clears it.
Every exit path prints `BOARD MAY STILL CARRY THE 60 s BUILD` while it is set.

## Stop conditions

Any of these ends the run as `STOPPED` and the runner exits `3` (or `2` for a
refusal before any step). No later step runs in that session.

- preflight findings, a missing confirmation, a bad or vanished port, or no TTY;
- `bench_log.py u2` or `restore_log.py` exit `3` (STOP: unexpected `[lock]`,
  repeated `[boot]`, reset or brownout, a `[timer]` after the restore);
- no output at all, `serial_capture.py` exit `2`, or three early or
  incomplete captures for one step;
- an upload or build child exiting nonzero (see resume: this is "unknown", not
  "failed");
- an observation answered `yes` for heat, smell, buzzing or motion;
- a resume whose commit, file hashes or journal fail the checks below.

On STOP the runner prints, as the quickstart and wiring guide say: switch off
any servo power, unplug USB, disconnect external power, report. It then
offers nothing further except `--restore-only` (below), after the operator has
unplugged and re-inspected, and only with a fresh round of confirmations.

## Interruption and resume

`--resume DIR` reads the journal and rebuilds state. Resume starts from zero
trust in the bench: **all four confirmations and the port are asked again**,
as the checklists already require after power loss, replug, port change or
session restart. Earlier captures stay valid evidence and are re-hashed and
re-analyzed read-only, not discarded.

| Last journal event for the step | What resume does |
|---|---|
| `step_done` | Skips it. Hashes the saved capture and reruns the analyzer, printing the result again. A changed hash is a STOP. |
| `upload_started`, no end (killed, power loss, Ctrl-C) | **Upload outcome unknown.** No upload. Offers: take an observation capture (s3 or s5 rules) to see what is running, or an explicit re-upload (below). |
| `upload_done`, exit `0` | Upload is not repeated, ever, within this run. Continues at the capture. |
| `upload_done`, exit nonzero | Also unknown: a flash may have been partial. Same offer as above. |
| `capture_started`, no end | Keeps the partial file, journals `capture_abandoned`, next capture uses a new name. |
| `capture_done`, early (`1`) | Keeps the file; the analyzer will say incomplete; counts toward the three-capture limit. |
| `STOPPED` | Only `status` and `--restore-only`. |

**Explicit re-upload** needs all of: `--allow-reupload s2` (or `s4`) on the
command line, a typed reason (journaled), the full confirmations and typed
port of this session, and the typed `UPLOAD` at `bench.sh`'s own prompt. It
is allowed once per step per run; more needs a new run directory.

`SIGINT` and `SIGTERM` are forwarded to the child (`bench.sh` and
`serial_capture.py` already clean up), the runner waits a few seconds, kills
only its own child, journals `interrupted`, prints the restore warning if set
and exits `130`. `SIGKILL` and power loss are covered by the
write-ahead journal above.

`--restore-only` skips s2 and s3 and runs s4 and s5 for a board that may carry
the 60 s build. It follows the same prompts, port rules and upload rules.

## Outputs and exit codes

The runner prints each child's output as it is, then a closing summary: steps
done, unknown or stopped, capture file names and hashes, and the suggested
`python3 tools/u2_packet.py meta.json u2-capture-01.txt restore-capture-01.txt`.
Metadata, photos and the `synthetic` flag are the operator's, written by hand.
Stage B waits for remote review, as in the wiring guide.

| Exit | Meaning |
|---|---|
| `0` | s0-s5 done: both serial sequences complete, board restore finished. Serial evidence only; not an acceptance. |
| `1` | Not finished: incomplete analysis, unknown upload, or the operator stopped at a prompt. |
| `2` | Refused or invalid: no TTY, bad port, existing run directory, `BENCH_DRY_RUN` without `--dry-run`, missing tool. |
| `3` | STOPPED. |
| `130` | Interrupted. |

## Synthetic test plan

For a future `tools/test_stage_a_run.py`. Run it with
`PATH=/usr/bin:/bin` plus a stub directory first on `PATH`, in the style of
`test_stage_a_checklist.py` and `test_bench_upload_guard.py`: a temp repo
copy, fake `HOME`, a plain file as the "port", and a stub `arduino-cli` that
logs its arguments and prints canned serial lines. It opens no real port and
flashes nothing. Operator input is driven through a pseudo-terminal (`pty`),
so the TTY checks are real. It runs on the host only, like the other
host-only tests listed in the index.

| Test | Asserts |
|---|---|
| No TTY | Piped stdin or stdout: exit `2`, stub never called, no run directory content beyond a refusal. |
| Confirmations typed | Enter or a wrong word leaves an item unconfirmed; exit `1`, no `bench.sh` call. Each of the four is needed. |
| No auto port | No `--port` flag, `PORT` env or single candidate in `/dev` selects anything; `PORT`, `-x`, empty, control characters and a missing path are refused; retype mismatch is refused. |
| Upload guard | The stub `bench.sh` child sees a TTY on stdin (not a pipe); only the test's pty input writes `UPLOAD`; a source scan finds no `UPLOAD` literal sent to a child; typing anything else cancels with no stub `upload` call. |
| Dry run | `BENCH_DRY_RUN=1` without `--dry-run` refused; with it, no stub `upload`, journal marks a rehearsal, resuming it as real is refused. |
| Bounded captures | Seconds above the step cap or 600 are refused; `serial_capture.py` is called with the capped value; a fourth capture for a step is refused; file names never repeat; an existing name is never overwritten. |
| One at a time | A held `run.lock` blocks a second runner; stale lock needs confirmation; capture never starts during an upload. |
| Order | s3 is refused before s2 `upload_done`; s4 before s3; s5 before s4. |
| Happy path | Canned U2 and restore captures give analyzer exits `0`, runner exit `0`, summary lists hashes and the packet command, and states serial evidence only. |
| STOP from log | A canned `[lock]` line, a repeated `[boot]` or a `[timer]` after the restore gives exit `3`, the unplug text, and no later step. |
| Observation stop | `yes` to heat, smell, buzzing or motion gives exit `3`. |
| Interrupt | `SIGINT` mid-capture and mid-upload: child ended, journal has `interrupted`, exit `130`, restore warning shown when set. |
| Resume, killed upload | Journal cut after `upload_started`: resume asks all confirmations again, makes no stub `upload` call, offers observe or re-upload. |
| Resume, finished upload | Journal with `upload_done` `0`: resume skips to capture and never calls `upload` for that step. |
| Re-upload gate | Needs flag, reason, fresh confirmations and typed `UPLOAD`; a second re-upload for a step is refused. |
| Resume integrity | Changed capture hash, changed `HEAD` or a torn journal line other than the last: STOP; a torn last line is ignored and reported. |
| Restore pending | Killing the run after s2 starts and exiting by any path prints the 60 s warning until s5 exit `0`. |
| No side effects | Tool files, tracked sources and `docs/` unchanged; the only writes are inside the run directory; no network, no install. |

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
