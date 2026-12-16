"""Validate a JSON index of bench evidence (units U2-U6); see docs/EVIDENCE_INDEX.md."""

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path, PurePosixPath
import subprocess
import sys

STATUSES = ("not_run", "incomplete", "conditional", "fail", "pass")
KINDS = ("log", "record", "csv", "photo", "video")
# Minimum indexed files per unit, derived from the documented "Send back"
# lists. This is a file-kind/count floor, NOT a check of every Send back item
# (see "Not enforced" in docs/EVIDENCE_INDEX.md). A fail/conditional result
# needs the first kind of its unit; a pass needs all kinds, at least this many of each.
EVIDENCE = {"U2": {"log": 1, "photo": 1}, "U3": {"log": 1, "photo": 1, "video": 1},
            "U4": {"record": 1, "photo": 1}, "U5": {"csv": 2, "photo": 1},
            "U6": {"record": 1, "photo": 1, "video": 1, "log": 1}}
PRIMARY = {"U2": "log", "U3": "log", "U4": "record", "U5": "csv", "U6": "record"}
CONDITIONAL = {"U4"}  # only the U4 pass line has a documented middle band
PREREQ = {"U3": "U2"}  # docs/BENCH_WIRING.md: "B - Only after U2 passes"
# Existing analyzer: (script, extra args, {exit code: status}). U5 has none here.
ANALYZERS = {("U2", "log"): ("bench_log.py", ["u2"], {0: "pass", 1: "incomplete", 3: "fail"}),
             ("U3", "log"): ("bench_log.py", ["u3"], {0: "pass", 1: "incomplete", 3: "fail"}),
             ("U4", "record"): ("u4_current.py", [], {0: "pass", 1: "conditional", 2: "incomplete", 3: "fail"}),
             ("U6", "record"): ("u6_record.py", [], {0: "pass", 2: "incomplete", 3: "fail"})}
# Extension audit for photo/video only: a name that is plainly the other media
# type is a labelling mix-up. Unlisted extensions are accepted; media format and content are not decoded or checked.
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tif", ".tiff", ".bmp", ".gif"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".3gp"}
OTHER_EXT = {"photo": VIDEO_EXT, "video": PHOTO_EXT}
HERE = Path(__file__).resolve().parent


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate field {key}")
        obj[key] = value
    return obj


def relative_path(value):
    if not isinstance(value, str) or not value or "\\" in value:
        return None
    rel = PurePosixPath(value)
    if not rel.parts or rel.is_absolute() or ".." in rel.parts:
        return None
    return rel


def parse_time(value):
    """Timezone-aware ISO 8601 timestamp, or None."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return None
    return when if when.utcoffset() is not None else None


def check_artifact(unit, art, base, index_synthetic, seen, errors):
    where = f"{unit} artifact {art.get('path') if isinstance(art, dict) else art!r}"
    if not isinstance(art, dict) or set(art) - {"kind", "path", "sha256", "synthetic", "recorded_at"} \
            or not {"kind", "path", "synthetic"} <= set(art):
        errors.append(f"{where}: needs kind, path, synthetic (optional sha256, recorded_at) only")
        return None, None
    if art["kind"] not in KINDS or not isinstance(art["synthetic"], bool) or not isinstance(art["path"], str):
        errors.append(f"{where}: invalid kind, path or synthetic")
        return None, None
    if "recorded_at" in art and parse_time(art["recorded_at"]) is None:
        errors.append(f"{where}: recorded_at must be an ISO 8601 timestamp with a UTC offset or Z")
    if index_synthetic and not art["synthetic"]:
        errors.append(f"{where}: real artifact inside a synthetic index")
    rel = relative_path(art["path"])
    if rel is None:
        errors.append(f"{where}: path must be relative and stay under the index directory")
        return None, None
    if rel.suffix.lower() in OTHER_EXT.get(art["kind"], ()):
        errors.append(f"{where}: kind {art['kind']} but the file extension {rel.suffix} is the other media type")
    path = (base / rel).resolve()
    if base not in path.parents:
        errors.append(f"{where}: path escapes the index directory")
    elif not path.is_file():
        errors.append(f"{where}: file not found")
    else:
        if path in seen:
            errors.append(f"{where}: file already used by {seen[path]}")
        seen[path] = unit
        data = path.read_bytes()
        # Photo/video only: identical non-empty bytes under two paths are one
        # capture counted twice. Empty files and other kinds (templates) are exempt.
        if data and art["kind"] in OTHER_EXT:
            key = ("bytes", hashlib.sha256(data).digest())
            if key in seen:
                errors.append(f"{where}: same bytes as {seen[key][1]} artifact {seen[key][0]} ({seen[key][2]})")
            else:
                seen[key] = (art["path"], art["kind"], seen[path])
        pinned = art.get("sha256")
        digest = None
        if pinned is not None or (unit == "U5" and art["kind"] == "csv"):
            digest = hashlib.sha256(data).hexdigest()
        if pinned is not None and (not isinstance(pinned, str) or pinned.lower() != digest):
            errors.append(f"{where}: sha256 mismatch")
        if not art["synthetic"] and b"SYNTHETIC" in data[:1024]:
            errors.append(f"{where}: content says SYNTHETIC but artifact is labelled real")
        return path, digest
    return None, None


def check_packet_references(meta_path, synthetic, artifacts):
    meta = json.loads(meta_path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    if not isinstance(meta, dict) or meta.get("schema") != "u5-packet/1":
        return ["U5 packet metadata must be a u5-packet/1 object"]
    if meta.get("synthetic") is not synthetic:
        return ["U5 packet metadata synthetic flag must match the index"]

    errors = []
    rounds = []
    for key in ("initial_csv_sha256", "verify_csv_sha256"):
        pinned = meta.get(key)
        matches = [rel for kind, rel, digest in artifacts
                   if kind == "csv" and isinstance(pinned, str) and pinned.lower() == digest]
        if len(matches) != 1:
            errors.append(f"U5 packet {key} must match exactly one eligible indexed U5 csv")
        else:
            rounds.append(matches[0])
    if len(rounds) == 2 and rounds[0] == rounds[1]:
        errors.append("U5 packet initial and verification references must name distinct CSVs")

    photo = relative_path(meta.get("wiring_photo"))
    if not any(kind == "photo" and rel == photo for kind, rel, _ in artifacts):
        errors.append("U5 packet wiring_photo must match an eligible indexed U5 photo path")
    return errors


def analyze(unit, kind, path):
    script, args, table = ANALYZERS[(unit, kind)]
    run = subprocess.run([sys.executable, "-I", str(HERE / script), *args, str(path)],
                         capture_output=True, text=True, timeout=60)
    return table.get(run.returncode, f"analyzer-exit-{run.returncode}")


def validate(index, base, *, u5_meta=None):
    errors = []
    if not isinstance(index, dict) or set(index) != {"schema", "synthetic", "units"} \
            or index["schema"] != "bench-evidence-index/1" or not isinstance(index["synthetic"], bool) \
            or not isinstance(index["units"], dict):
        raise ValueError("index needs exactly schema 'bench-evidence-index/1', synthetic (bool), units (object)")
    synthetic, units, seen = index["synthetic"], index["units"], {}
    statuses = {}
    times = {}
    packet_artifacts = []
    for unit in units:
        if unit not in EVIDENCE:
            errors.append(f"unknown unit {unit!r} (expected {', '.join(EVIDENCE)})")
    for unit in EVIDENCE:
        entry = units.get(unit)
        if entry is None:
            errors.append(f"{unit}: missing explicit status")
            continue
        if not isinstance(entry, dict) or set(entry) != {"status", "artifacts"} \
                or not isinstance(entry["artifacts"], list):
            errors.append(f"{unit}: needs exactly status and artifacts (list)")
            continue
        status, arts = entry["status"], entry["artifacts"]
        if status not in STATUSES:
            errors.append(f"{unit}: unknown status {status!r}")
            continue
        statuses[unit] = status
        if status == "conditional" and unit not in CONDITIONAL:
            errors.append(f"{unit}: conditional is not documented for this unit")
        if status == "not_run" and arts:
            errors.append(f"{unit}: not_run must not list artifacts")
        counted = []
        for art in arts:
            path, digest = check_artifact(unit, art, base, synthetic, seen, errors)
            when = parse_time(art.get("recorded_at")) if isinstance(art, dict) else None
            if when is not None:
                times.setdefault(unit, []).append(when)
            # A synthetic artifact counts only inside a synthetic (format-demo) index.
            if path is not None and (synthetic or art["synthetic"] is False):
                counted.append((art["kind"], path))
                if unit == "U5" and u5_meta is not None:
                    packet_artifacts.append((art["kind"], relative_path(art["path"]), digest))
        need = {} if status in ("not_run", "incomplete") else (
            EVIDENCE[unit] if status == "pass" else {PRIMARY[unit]: 1})
        for kind, count in need.items():
            if [k for k, _ in counted].count(kind) < count:
                errors.append(f"{unit}: {status} needs at least {count} {'' if synthetic else 'real '}{kind} file(s) indexed")
        for kind, path in counted:
            if (unit, kind) in ANALYZERS and status != "not_run":
                got = analyze(unit, kind, path)
                if got != status:
                    errors.append(f"{unit}: claims {status} but analyzer reads {kind} as {got}")
        prereq = PREREQ.get(unit)
        if prereq and status != "not_run":
            required = units.get(prereq)
            if not isinstance(required, dict) or required.get("status") != "pass":
                errors.append(f"{unit}: documented prerequisite {prereq} is not pass")
            # Order audit, only where both units carry timestamps: U3 evidence
            # must not predate the earliest U2 evidence ("Only after U2 passes").
            if times.get(unit) and times.get(prereq) and min(times[unit]) < min(times[prereq]):
                errors.append(f"{unit}: has evidence recorded before the earliest {prereq} evidence")
    if not errors and u5_meta is not None:
        errors.extend(check_packet_references(u5_meta, synthetic, packet_artifacts))
    return errors, statuses


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", help="UTF-8 JSON index file; paths resolve under its directory")
    parser.add_argument("--u5-meta", type=Path, help="check U5 packet CSV hashes and wiring photo against the index")
    args = parser.parse_args()
    try:
        path = Path(args.index).resolve()
        index = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        errors, statuses = validate(index, path.parent, u5_meta=args.u5_meta)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"INVALID: {error}")
        return 2
    if errors:
        print(*(f"INVALID: {e}" for e in errors), sep="\n")
        return 2
    print(*(f"{u}: {s}" for u, s in statuses.items()), sep="\n")
    if args.u5_meta is not None:
        print("CONSISTENT: U5 packet CSV hashes and wiring photo reference agree with the index")
    if index["synthetic"]:
        print("SYNTHETIC: format example only; no physical result is established")
        return 4
    open_units = [u for u, s in statuses.items() if s in ("not_run", "incomplete")]
    if open_units:
        print(f"VALID, UNPERFORMED: {', '.join(open_units)} not run or incomplete")
        return 1
    print("VALID: every unit has recorded evidence (statuses above; fail/conditional are not passes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
