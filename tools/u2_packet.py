"""Print a U2 record packet for a saved bench capture.

  python3 tools/u2_packet.py metadata.json capture.txt

Metadata is a UTF-8 JSON object with nonblank strings for commit, board,
port, photo and production_restore_log, plus a boolean synthetic field.
For example:
  {"commit":"2168ba9", "board":"ESP32-WROOM-32", "port":"/dev/ttyUSB0",
   "photo":"wiring.jpg", "production_restore_log":"flash-main.txt", "synthetic":true}

Only metadata and the saved capture are read. Exit 0 means complete serial
sequence, 1 incomplete, 2 invalid input, 3 STOP, and 4 synthetic example.
Physical observations and production restore must be confirmed separately.
"""

import argparse
import json
from pathlib import Path
import subprocess
import sys

ANALYZER = Path(__file__).resolve().with_name("bench_log.py")
REFERENCES = ("commit", "board", "port", "photo", "production_restore_log")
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
    for key in REFERENCES:
        value = meta.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} must be a nonblank string")
    return meta


def packet(meta, capture):
    if not capture.is_file():
        raise ValueError(f"capture must be a saved file: {capture}")
    data = capture.read_bytes()
    # Use the same synthetic header convention as the bench evidence index.
    if not meta["synthetic"] and b"SYNTHETIC" in data[:1024]:
        raise ValueError("capture says SYNTHETIC but metadata says synthetic=false")
    run = subprocess.run([sys.executable, "-I", "-X", "utf8", str(ANALYZER), "u2", "-"],
                         input=data, capture_output=True, timeout=60)
    if run.returncode not in OUTCOME:
        detail = run.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"bench_log.py exited {run.returncode}: {detail}")
    outcome = OUTCOME[run.returncode]
    if meta["synthetic"]:
        outcome = "SYNTHETIC example. No physical result is established."
    header = ["U2 record packet", f"Outcome: {outcome}", "",
              f"capture: {json.dumps(str(capture), ensure_ascii=False)}"]
    header.extend(f"{key}: {json.dumps(meta[key], ensure_ascii=False)}" for key in REFERENCES)
    header.extend(["", "References are operator-supplied. Confirm production boot and sleep "
                   "from the restore evidence.", "", f"bench_log.py u2 (exit {run.returncode})", ""])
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
