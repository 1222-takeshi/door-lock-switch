"""Cross-check the U5 claim of a bench evidence index against the U5 packet.

  python3 tools/u5_crosscheck.py index.json meta.json

Runs the existing tools unchanged: tools/evidence_index.py on the index, then
tools/u5_packet.py on the two U5 csv files the index lists, matched to the
rounds by the metadata's initial_csv_sha256 / verify_csv_sha256. No new pass
line: the U5 result is still 'u5-calc --verify'. Nothing is edited.
Exit 0 U5 pass and packet pass agree (real), 1 U5 not_run/incomplete (never a
pass; the packet is not run), 2 invalid or the two disagree, 3 U5 fail and
packet fail/stop agree, 4 synthetic (format example, never a pass).
"""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PACKET = {0: "pass", 2: "invalid", 3: "fail", 4: "synthetic"}  # u5_packet.py exit codes


def run(*args):
    done = subprocess.run([sys.executable, "-I", *map(str, args)], capture_output=True, text=True, timeout=120)
    return done.returncode, done.stdout + done.stderr


def crosscheck(index_path, meta_path):
    code, out = run(HERE / "evidence_index.py", index_path)
    if code not in (0, 1, 4):
        return 2, [f"INVALID: evidence index rejected (exit {code})", out.rstrip()]
    index = json.loads(index_path.read_text(encoding="utf-8"))
    status, synthetic = index["units"]["U5"]["status"], index["synthetic"]
    lines = [f"index U5: {status}{' (synthetic index)' if synthetic else ''}"]
    if status in ("not_run", "incomplete"):
        return 1, lines + ["UNPERFORMED: U5 is not run or incomplete; packet not checked; not a pass"]
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if not isinstance(meta, dict):
        return 2, lines + ["INVALID: metadata must be a JSON object"]
    if meta.get("synthetic") is not synthetic:
        return 2, lines + [f"INCONSISTENT: index synthetic={synthetic} but packet metadata synthetic={meta.get('synthetic')!r}"]
    # Same counting rule as evidence_index.py: in a real index only real-labelled files count.
    csvs = {}
    for art in index["units"]["U5"]["artifacts"]:
        if art["kind"] == "csv" and (synthetic or art["synthetic"] is False):
            path = index_path.parent / art["path"]
            csvs.setdefault(hashlib.sha256(path.read_bytes()).hexdigest(), path)
    rounds = []
    for key in ("initial_csv_sha256", "verify_csv_sha256"):
        pinned = meta.get(key)
        if not isinstance(pinned, str):
            return 2, lines + [f"INVALID: metadata needs {key} to match the indexed U5 csv files"]
        if pinned.lower() not in csvs:
            return 2, lines + [f"INCONSISTENT: {key} is not one of the indexed U5 csv files"]
        rounds.append(csvs[pinned.lower()])
    code, out = run(HERE / "u5_packet.py", meta_path, *rounds)
    packet = PACKET.get(code, f"exit-{code}")
    outcome = next((l for l in out.splitlines() if l.startswith(("Outcome: ", "INVALID", "MISSING", "UNKNOWN"))), "")
    lines += [f"packet: {packet} (u5_packet.py exit {code}) on {rounds[0].name}, {rounds[1].name}", f"  {outcome}"]
    if packet == "synthetic" and synthetic:
        return 4, lines + ["SYNTHETIC: format example only; no physical result is established"]
    if (status, packet) == ("pass", "pass"):
        return 0, lines + ["CONSISTENT: index U5 pass agrees with the packet (photo and other Send back items not checked)"]
    if (status, packet) == ("fail", "fail"):
        return 3, lines + ["CONSISTENT: U5 fail recorded by both; not a pass"]
    return 2, lines + [f"INCONSISTENT: index claims U5 {status} but the packet reads {packet}"]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("index")
    parser.add_argument("metadata")
    args = parser.parse_args()
    try:
        code, lines = crosscheck(Path(args.index).resolve(), Path(args.metadata))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        code, lines = 2, [f"INVALID: {error}"]
    print(*lines, sep="\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
