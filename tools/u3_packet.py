"""Print a U3 record packet for a saved bench capture.

  python3 tools/u3_packet.py metadata.json capture.txt

Metadata is a UTF-8 JSON object with a boolean synthetic field and nonblank
strings for commit, board, port, u2_record, production_restore_log,
stage_b_checklist, photo, video, first_press_direction and supply. Record
references to the U2 result, verified production boot and sleep, Stage B
checklist, wiring photo and horn video. Use the first press direction seen
from the horn side and describe the supply used. References are labels or
paths. Only metadata and capture are read.

Mark example runs synthetic=true. A SYNTHETIC marker in the first KiB of the
capture requires that label.

Exit 0 means complete serial sequence, 1 incomplete, 2 invalid input,
3 STOP, and 4 synthetic example. Confirm physical behavior separately.
"""

import argparse
import json
from pathlib import Path
import subprocess
import sys

ANALYZER = Path(__file__).resolve().with_name("bench_log.py")
REFERENCES = ("commit", "board", "port", "u2_record", "production_restore_log",
              "stage_b_checklist", "photo", "video")
OBSERVATIONS = ("first_press_direction", "supply")
OUTCOME = {0: "COMPLETE serial sequence", 1: "INCOMPLETE serial sequence", 3: "STOP"}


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
    for key in (*REFERENCES, *OBSERVATIONS):
        value = meta.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} must be a nonblank string")
    return meta


def packet(meta, capture):
    if not capture.is_file():
        raise ValueError(f"capture must be a saved file: {capture}")
    data = capture.read_bytes()
    # Match the synthetic header convention in the U2 packet and evidence index.
    if not meta["synthetic"] and b"SYNTHETIC" in data[:1024]:
        raise ValueError("capture says SYNTHETIC but metadata says synthetic=false")
    run = subprocess.run([sys.executable, "-I", "-X", "utf8", str(ANALYZER), "u3", "-"],
                         input=data, capture_output=True, timeout=60)
    if run.returncode not in OUTCOME:
        detail = run.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"bench_log.py exited {run.returncode}: {detail}")
    outcome = OUTCOME[run.returncode]
    if meta["synthetic"]:
        outcome = "SYNTHETIC example. No physical result is established."
    header = ["U3 record packet", f"Outcome: {outcome}", "", "Operator-supplied references",
              f"capture: {json.dumps(str(capture), ensure_ascii=False)}"]
    header.extend(f"{key}: {json.dumps(meta[key], ensure_ascii=False)}" for key in REFERENCES)
    header.extend([
        "", "Stage B in docs/BENCH_WIRING.md covers the U2 pass, verified production boot and "
        "sleep, and wiring review before U3.",
        "See docs/BENCH_QUICKSTART.md for the U3 pass, stop, and reporting criteria.",
        "", "Physical observations (operator-supplied)",
    ])
    header.extend(f"{key}: {json.dumps(meta[key], ensure_ascii=False)}" for key in OBSERVATIONS)
    header.extend([
        "Confirm separately by observation",
        "- The horn alternates sides, returns to centre, and moves to the upper side on the "
        "first tap after the USB power cycle. Check the swing and hold against the quickstart.",
        "- Each tap produces one action. Check for motion without a tap or repeated activation "
        "while the button is released.",
        "- Record any physical stop signs from Stage B or U3.",
        "", f"bench_log.py u3 (exit {run.returncode})", "",
    ])
    print("\n".join(header) + run.stdout.decode("utf-8"), end="")
    return 4 if meta["synthetic"] else run.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    try:
        return packet(read_metadata(args.metadata), args.capture)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as error:
        print(f"INVALID: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
