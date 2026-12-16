# Bench evidence index (U2-U6)

`python3 tools/evidence_index.py index.json` checks a JSON index of what was
actually done on the bench, so real artifacts, synthetic examples and units
nobody has run cannot be mixed up. Python 3.8+, no dependencies. Tests:
`python3 tools/test_evidence_index.py` (all synthetic, run in hosted CI).

```json
{"schema": "bench-evidence-index/1", "synthetic": false,
 "units": {"U2": {"status": "pass", "artifacts": [
   {"kind": "log", "path": "u2/capture.txt", "sha256": "<optional>", "synthetic": false},
   {"kind": "photo", "path": "u2/board.jpg", "synthetic": false}]},
  "U3": {"status": "not_run", "artifacts": []}}}
```

All of U2-U6 need an explicit status (`not_run`, `incomplete`, `conditional`,
`fail`, `pass`); unknown or duplicate units, statuses and fields are rejected.
Paths are relative to the index file's directory; absolute paths, `..`,
symlink escapes, missing files, a file listed twice and a wrong `sha256` are
invalid. `kind` is `log`, `record`, `csv`, `photo` or `video`.

## Rules

- `conditional` is accepted only for U4 (the 0.2-1.0 mA band in
  `BENCH_QUICKSTART.md`); the U2, U3, U5 and U6 pass lines have no such band.
- `not_run` lists no artifacts. `incomplete` may list some. `fail` and
  `conditional` need the unit's measurement file (U2/U3 `log`, U4/U6
  `record`, U5 `csv`). `pass` needs a **minimum set of indexed files**, one
  kind per documented "Send back" file artifact: U2 log+photo; U3
  log+photo+video; U4 record+photo; U5 two csv (rounds)+photo; U6
  record+photo+video+log. This is a floor on file kinds and counts, not a
  check that every "Send back" item is present (see "Not enforced").
  Every entry in `artifacts` must be an object; a string, number, null or
  list is invalid (exit 2), never skipped.
- Prerequisite graph (documented only): **U3 needs U2 = pass**
  (`BENCH_WIRING.md`, "Only after U2 passes"). Nothing else is ordered:
  U4, U5 and U6 are self-contained sessions the owner may run in any order.
- Where an analyzer exists, the claimed status must equal its reading of the
  artifact, with its criteria unchanged: `bench_log.py` for U2/U3 `log`
  (0 pass, 1 incomplete, 3 fail), `u4_current.py` for U4 `record`,
  `u6_record.py` for U6 `record`. There is none for U5 `csv`
  (`bench.sh u5-calc` takes extra arguments), so U5 is checked for files only.
- Synthetic: the index flag `synthetic` is required. In a synthetic index every
  artifact must be labelled synthetic and the output is a format example
  (exit 4) whatever the statuses say. In a real index a synthetic-labelled
  artifact never counts toward `fail`, `conditional` or `pass`. A file whose
  first KiB contains `SYNTHETIC` (as `tools/samples/` do) cannot be labelled real.

## Photo/video labelling

Only the file extension is audited: a `photo` named like a video (`.mp4`,
`.mov`, `.webm`, ...) or a `video` named like a photo (`.jpg`, `.png`,
`.heic`, ...) is invalid, because the kind counts toward `pass` and a
mislabelled file would otherwise satisfy it. Other or missing extensions are
accepted. The media format and content are not decoded or checked: its real format, resolution, length or
subject are not checked, and a renamed file passes.

## Duplicate media bytes

Two `photo`/`video` artifacts with byte-identical, non-empty content under
different paths are invalid: one capture would count twice toward `pass`.
Empty files and other kinds (`log`, `record`, `csv`, which may legitimately
share template content) are not compared. Only exact bytes are compared: a
re-encoded, resized or edited copy of the same capture is not detected.

## Timestamps and order

An artifact may carry an optional `recorded_at`: ISO 8601 with a UTC offset or
`Z` (e.g. `2026-01-05T10:00:00Z`). A malformed or offset-less value is invalid.
It is never required and is an operator claim, not proof of when a file was
made. The only ordering audited is the documented prerequisite: if both U2 and
U3 artifacts carry `recorded_at`, no U3 timestamp may be earlier than the
earliest U2 timestamp. Nothing else is ordered, and no age or future-date
limit is applied.

## Not enforced

The index checks files by kind and count only. These "Send back" items
(`BENCH_QUICKSTART.md`) are not checked and remain operator attestation, or
are only checked where an analyzer reads the file:

- U2: the measured interval and the board marking (the log is analyzed;
  the photo is only counted).
- U3: which way the first press turned and the supply used (the log is
  analyzed; photo and video are only counted).
- U4: one photo per configuration (a, b, c); a single photo satisfies the
  count. The optional timer peak and the `flash-main` confirmation.
- U5: the two `u5-calc` outputs, the candidate and any ratio, the measured
  R_TOP and R_BOT, and the meter and supply models. Only that two csv files
  and a photo exist.
- U6: the photo contents, the video showing 20 cycles, and the boot log
  contents (only the record is analyzed, by `u6_record.py`; the other files
  are only counted).
- For every unit: that a photo or video shows what the document asks for.

A `pass` here means "the minimum indexed files exist and agree with the
analyzers", not "every Send back item was delivered".

## Bundle consistency

Run `python3 tools/evidence_index.py index.json --u5-meta meta.json` to inspect
bundle consistency. The regular index checks run first, including file
existence, any SHA-256 pins in the index, and the existing analyzers.

For the packet reference check, use `u5-packet/1` metadata with a `synthetic`
flag matching the index. Each of `initial_csv_sha256` and `verify_csv_sha256`
must identify exactly one indexed U5 CSV by its actual contents, and the two
must identify different files. These hashes are required for this check even
if the index itself omits the CSV hashes. Set `wiring_photo` to the indexed U5
photo path relative to the index directory. In a real index, only real-labelled
files can match the packet references.

The command writes its report to stdout and uses the index exit codes below.
A reference mismatch returns 2. An agreeing synthetic bundle returns 4.
Use the U5 cross-check below to compare the recorded U5 outcome with the
calculator. The bundle check verifies references and leaves the files intact.
Tests: `python3 tools/test_evidence_bundle.py`.

## U5 cross-check with the packet

`python3 tools/u5_crosscheck.py index.json meta.json` runs this validator and
then `tools/u5_packet.py` on the two U5 `csv` files the index lists (matched
to the rounds by the metadata's `initial_csv_sha256`/`verify_csv_sha256`,
both required). Both tools run unchanged; no pass line is added. Exit 0 U5
`pass` and packet pass agree; 1 U5 `not_run`/`incomplete` (packet not run,
never a pass); 2 invalid, a hash that is not an indexed U5 csv, or the index
claim and the packet disagree; 3 U5 `fail` and packet fail/stop agree; 4
synthetic. The photo and the other "Send back" items stay unchecked. Tests:
`python3 tools/test_u5_crosscheck.py` (synthetic; not run by hosted CI).

## Filling missing hashes

`python3 tools/evidence_hash.py index.json --out NEW.json` writes a copy of the
index with `sha256` added to each artifact that has none. It first runs the
same validation as `evidence_index.py` (files, existing pins, analyzers) and
refuses, writing nothing, if the index is invalid, if an existing `sha256` is
wrong, or if one is `null`. Existing pins are kept as written. Statuses, paths,
kinds, `synthetic` labels and `recorded_at` values are copied unchanged, and the
tool sets no status or criterion: run `evidence_index.py` on the new file for
the verdict. `NEW.json` must be a new file in the index's directory (paths are
relative to it) and is never overwritten. Exit 0 written, 2 refused.
A hash records the bytes as they are now; it does not show the file is genuine.
Tests: `python3 tools/test_evidence_hash.py` (synthetic; not run by hosted CI).

## Exit codes

| Code | Meaning |
|---|---|
| 0 | valid real index; every unit has recorded evidence (not `not_run`/`incomplete`). **Not** "all passed": read the statuses |
| 1 | valid real index with unperformed (`not_run`) or `incomplete` units listed |
| 2 | invalid claims, structure or unreadable input (each reason printed) |
| 4 | valid synthetic index; no physical result established |

## Limitations

The index shows that the claimed files exist, are unchanged (if hashed) and are
consistent with the analyzers, and that the minimum file kinds/counts are
present. It does not check the textual or per-configuration items listed
under "Not enforced". It cannot show that a photo, video or log is
genuine, was taken on this board, or that unobserved physical behaviour
(servo motion, LED, forces, clearances, toggle counts) happened: those stay
the operator's attestation. The `SYNTHETIC` content check and the label are
honesty aids, not detection. U3's prerequisite does not check that production
firmware was restored after the U2 build. Statuses are claims by the index
author; only the analyzer-backed units are cross-checked.
