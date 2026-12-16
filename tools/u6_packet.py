"""Render a U6 packet on stdout from a saved record.

  python3 tools/u6_packet.py metadata.json record.json

Metadata is a UTF-8 JSON object with a boolean synthetic field. Optional
photo and video fields are nonblank references. The record follows
docs/U6_RECORD.md and carries the press boot log or its reference.

Mark example records synthetic=true in metadata. A SYNTHETIC marker in
the first KiB of the record requires that label.

Exit 0 means the recorded observations meet the validator's criteria,
2 invalid or incomplete, 3 fail or stop, and 4 synthetic example.
"""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from textwrap import indent

VALIDATOR = Path(__file__).resolve().with_name("u6_record.py")
REFERENCES = ("photo", "video")
OUTCOMES = {0: "Recorded U6 bench criteria met",
            2: "Invalid or incomplete U6 record",
            3: "U6 record reports a failure or stop"}


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate field {key}")
        obj[key] = value
    return obj


def read_metadata(path):
    if not path.is_file():
        raise ValueError(f"metadata must be a saved file: {path}")
    meta = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    if not isinstance(meta, dict):
        raise ValueError("metadata must be a JSON object")
    if not isinstance(meta.get("synthetic"), bool):
        raise ValueError("synthetic must be a boolean")
    for key in REFERENCES:
        if key in meta and (not isinstance(meta[key], str) or not meta[key].strip()):
            raise ValueError(f"{key} must be a nonblank string")
    return meta


def packet(meta, record):
    if not record.is_file():
        raise ValueError(f"record must be a saved file: {record}")
    data = record.read_bytes()
    if not meta["synthetic"] and b"SYNTHETIC" in data[:1024]:
        raise ValueError("record says SYNTHETIC but metadata says synthetic=false")
    if not meta["synthetic"]:
        fields = json.loads(data.decode("utf-8"), object_pairs_hook=unique_object)
        if isinstance(fields, dict) and fields.get("synthetic") is True:
            raise ValueError("record says synthetic=true but metadata says synthetic=false")
    run = subprocess.run([sys.executable, "-I", "-X", "utf8", str(VALIDATOR), "-"],
                         input=data, capture_output=True, timeout=60)
    if run.returncode not in OUTCOMES:
        detail = run.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"u6_record.py exited {run.returncode}: {detail}")
    if run.stderr:
        print(run.stderr.decode("utf-8"), end="")
        return run.returncode

    outcome = OUTCOMES[run.returncode]
    report = run.stdout.decode("utf-8")
    label = "u6_record.py"
    if meta["synthetic"]:
        outcome = "SYNTHETIC example. No physical result is established."
        label = "u6_record.py on synthetic data"
        report = indent(report, "  ")
    print("U6 record packet", f"Outcome: {outcome}", "", "Operator-supplied references", sep="\n")
    print(f"record: {json.dumps(str(record))}")
    for key in REFERENCES:
        if key in meta:
            print(f"{key}: {json.dumps(meta[key])}")
    print("", "Review the rig photo, 20-cycle video and press boot log with the record.",
          "See docs/U6_RECORD.md and docs/BENCH_QUICKSTART.md for U6 observations.",
          "", f"{label} (exit {run.returncode})", sep="\n")
    print(report, end="")
    return 4 if meta["synthetic"] else run.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("record", type=Path)
    args = parser.parse_args()
    try:
        return packet(read_metadata(args.metadata), args.record)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as error:
        print(f"INVALID: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
