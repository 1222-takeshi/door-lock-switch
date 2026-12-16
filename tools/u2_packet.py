"""Print a U2 record packet for a saved bench capture.

  python3 tools/u2_packet.py metadata.json capture.txt [restore.txt]

Metadata is a UTF-8 JSON object with nonblank strings for commit, board,
port, photo and production_restore_log, plus a boolean synthetic field.
For example:
  {"commit":"2168ba9", "board":"ESP32-WROOM-32", "port":"/dev/ttyUSB0",
   "photo":"wiring.jpg", "production_restore_log":"flash-main.txt", "synthetic":true}

Only metadata and the saved files are read. The optional restore.txt is a saved
serial log taken after `tools/bench.sh flash-main`; tools/restore_log.py checks
it and the outcome combines both results (STOP beats incomplete). Without it
the packet is unchanged. Exit 0 means complete serial sequence (and restore log
sequence, if given), 1 incomplete, 2 invalid input, 3 STOP, and 4 synthetic
example. A restore log never makes a run physical: synthetic=true always exits 4
and a SYNTHETIC marker in the first KiB of either file requires synthetic=true.
Physical observations and which build is running must be confirmed separately.
"""

import argparse
import json
from pathlib import Path
import subprocess
import sys

ANALYZER = Path(__file__).resolve().with_name("bench_log.py")
RESTORE = Path(__file__).resolve().with_name("restore_log.py")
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


def read_saved(path, what, meta):
    if not path.is_file():
        raise ValueError(f"{what} must be a saved file: {path}")
    data = path.read_bytes()
    # Use the same synthetic header convention as the bench evidence index.
    if not meta["synthetic"] and b"SYNTHETIC" in data[:1024]:
        raise ValueError(f"{what} says SYNTHETIC but metadata says synthetic=false")
    return data


def run_analyzer(script, args, data):
    run = subprocess.run([sys.executable, "-I", "-X", "utf8", str(script), *args],
                         input=data, capture_output=True, timeout=60)
    if run.returncode not in OUTCOME:
        detail = run.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"{script.name} exited {run.returncode}: {detail}")
    return run


def packet(meta, capture, restore=None):
    data = read_saved(capture, "capture", meta)
    restore_data = None if restore is None else read_saved(restore, "restore log", meta)
    run = run_analyzer(ANALYZER, ["u2", "-"], data)
    restore_run = None if restore is None else run_analyzer(RESTORE, ["-"], restore_data)
    code = run.returncode
    outcome = OUTCOME[code]
    if restore_run is not None:
        # STOP beats incomplete beats complete.
        code = 3 if 3 in (code, restore_run.returncode) else max(code, restore_run.returncode)
        outcome = (f"{OUTCOME[code].split()[0]} (serial capture: {OUTCOME[run.returncode].split()[0]}, "
                   f"restore log: {OUTCOME[restore_run.returncode].split()[0]})")
    if meta["synthetic"]:
        outcome = "SYNTHETIC example. No physical result is established."
    header = ["U2 record packet", f"Outcome: {outcome}", "",
              f"capture: {json.dumps(str(capture), ensure_ascii=False)}"]
    header.extend(f"{key}: {json.dumps(meta[key], ensure_ascii=False)}" for key in REFERENCES)
    if restore is not None:
        header.append(f"restore_log_file: {json.dumps(str(restore), ensure_ascii=False)}")
    header.extend(["", "References are operator-supplied. Confirm production boot and sleep "
                   "from the restore evidence.", "", f"bench_log.py u2 (exit {run.returncode})", ""])
    text = "\n".join(header) + run.stdout.decode("utf-8")
    if restore_run is not None:
        text += f"\nrestore_log.py (exit {restore_run.returncode})\n\n" + restore_run.stdout.decode("utf-8")
    print(text, end="")
    return 4 if meta["synthetic"] else code


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("capture", type=Path)
    parser.add_argument("restore", type=Path, nargs="?", help="optional saved flash-main restore log")
    args = parser.parse_args()
    try:
        return packet(read_metadata(args.metadata), args.capture, args.restore)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as error:
        print(f"INVALID: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
