"""Validate a JSON index of bench evidence (units U2-U6); see docs/EVIDENCE_INDEX.md."""

import argparse
import hashlib
import json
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
HERE = Path(__file__).resolve().parent


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate field {key}")
        obj[key] = value
    return obj


def check_artifact(unit, art, base, index_synthetic, seen, errors):
    where = f"{unit} artifact {art.get('path') if isinstance(art, dict) else art!r}"
    if not isinstance(art, dict) or set(art) - {"kind", "path", "sha256", "synthetic"} \
            or not {"kind", "path", "synthetic"} <= set(art):
        errors.append(f"{where}: needs kind, path, synthetic (optional sha256) only")
        return None
    if art["kind"] not in KINDS or not isinstance(art["synthetic"], bool) or not isinstance(art["path"], str):
        errors.append(f"{where}: invalid kind, path or synthetic")
        return None
    if index_synthetic and not art["synthetic"]:
        errors.append(f"{where}: real artifact inside a synthetic index")
    rel = PurePosixPath(art["path"])
    if not art["path"] or "\\" in art["path"] or rel.is_absolute() or ".." in rel.parts:
        errors.append(f"{where}: path must be relative and stay under the index directory")
        return None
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
        digest = art.get("sha256")
        if digest is not None and (not isinstance(digest, str) or digest.lower() != hashlib.sha256(data).hexdigest()):
            errors.append(f"{where}: sha256 mismatch")
        if not art["synthetic"] and b"SYNTHETIC" in data[:1024]:
            errors.append(f"{where}: content says SYNTHETIC but artifact is labelled real")
        return path
    return None


def analyze(unit, kind, path):
    script, args, table = ANALYZERS[(unit, kind)]
    run = subprocess.run([sys.executable, "-I", str(HERE / script), *args, str(path)],
                         capture_output=True, text=True, timeout=60)
    return table.get(run.returncode, f"analyzer-exit-{run.returncode}")


def validate(index, base):
    errors = []
    if not isinstance(index, dict) or set(index) != {"schema", "synthetic", "units"} \
            or index["schema"] != "bench-evidence-index/1" or not isinstance(index["synthetic"], bool) \
            or not isinstance(index["units"], dict):
        raise ValueError("index needs exactly schema 'bench-evidence-index/1', synthetic (bool), units (object)")
    synthetic, units, seen = index["synthetic"], index["units"], {}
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
        if status == "conditional" and unit not in CONDITIONAL:
            errors.append(f"{unit}: conditional is not documented for this unit")
        if status == "not_run" and arts:
            errors.append(f"{unit}: not_run must not list artifacts")
        # Every entry is validated; a non-object entry is reported, never skipped.
        found = [(a.get("kind") if isinstance(a, dict) else None,
                  a.get("synthetic") if isinstance(a, dict) else None,
                  check_artifact(unit, a, base, synthetic, seen, errors))
                 for a in arts]
        # A synthetic artifact counts only inside a synthetic (format-demo) index.
        counted = [(k, p) for k, syn, p in found if p and (synthetic or syn is False)]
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
        if prereq and status != "not_run" and (units.get(prereq) or {}).get("status") != "pass":
            errors.append(f"{unit}: documented prerequisite {prereq} is not pass")
    return errors, {u: units[u]["status"] for u in EVIDENCE if isinstance(units.get(u), dict)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", help="UTF-8 JSON index file; paths resolve under its directory")
    args = parser.parse_args()
    try:
        path = Path(args.index).resolve()
        index = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        errors, statuses = validate(index, path.parent)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as error:
        print(f"INVALID: {error}")
        return 2
    if errors:
        print(*(f"INVALID: {e}" for e in errors), sep="\n")
        return 2
    print(*(f"{u}: {s}" for u, s in statuses.items()), sep="\n")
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
