"""Print a servo measurement record packet for saved caliper readings.

  python3 tools/servo_packet.py record.json

The record is one UTF-8 JSON object with a boolean synthetic field, nonblank
strings for commit, servo_model, caliper and photo, and the readings length,
width, thickness and shaft_offset in mm (JSON numbers or strings). Example:
  {"synthetic": true, "commit": "e2f587c", "servo_model": "9 g servo",
   "caliper": "digital caliper", "photo": "servo.jpg",
   "length": 22.4, "width": 22.2, "thickness": 11.8, "shaft_offset": 5.2}

Only the record is read; the readings are judged by the existing
tools/servo_dims.py, whose output is printed unchanged. Exit 0 all differences
within about 1 mm, 2 invalid input, 3 dimension warning, 4 synthetic example.
No fit is established: check the servo in the printed cradle.
"""

import argparse
import json
from pathlib import Path
import subprocess
import sys

CHECKER = Path(__file__).resolve().with_name("servo_dims.py")
REFERENCES = ("commit", "servo_model", "caliper", "photo")
READINGS = ("length", "width", "thickness", "shaft_offset")


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate field {key}")
        obj[key] = value
    return obj


def read_record(path):
    if not path.is_file():
        raise ValueError(f"record must be a saved file: {path}")
    # Keep numbers as written so the checker sees the operator's digits.
    record = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object,
                        parse_float=str, parse_int=str)
    if not isinstance(record, dict):
        raise ValueError("record must be a JSON object")
    if not isinstance(record.get("synthetic"), bool):
        raise ValueError("synthetic must be a boolean")
    for key in REFERENCES:
        value = record.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} must be a nonblank string")
    for key in READINGS:
        if not isinstance(record.get(key), str):
            raise ValueError(f"{key} must be a number or string in mm")
    return record


def packet(record):
    args = [f"--{key.replace('_', '-')}={record[key]}" for key in READINGS]
    run = subprocess.run([sys.executable, "-I", "-X", "utf8", str(CHECKER), *args],
                         capture_output=True, timeout=60)
    out = run.stdout.decode("utf-8", errors="replace")
    if run.returncode not in (0, 3):
        detail = (out + run.stderr.decode("utf-8", errors="replace")).strip()
        raise ValueError(f"servo_dims.py exited {run.returncode}: {detail}")
    if record["synthetic"]:
        outcome = "SYNTHETIC example. No physical result is established."
    elif run.returncode == 0:
        outcome = "All differences within about 1 mm. No fit is claimed."
    else:
        outcome = "WARN: a difference is more than about 1 mm."
    lines = ["Servo measurement record packet", f"Outcome: {outcome}", ""]
    lines.extend(f"{key}: {json.dumps(record[key], ensure_ascii=False)}" for key in REFERENCES)
    lines.extend(f"{key}: {record[key]} mm" for key in READINGS)
    lines.extend(["", "References are operator-supplied. This is a dimension comparison, "
                  "not a fit check or print approval.", "",
                  f"servo_dims.py (exit {run.returncode})", ""])
    print("\n".join(lines) + out, end="")
    return 4 if record["synthetic"] else run.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("record", type=Path)
    args = parser.parse_args()
    try:
        return packet(read_record(args.record))
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as error:
        print(f"INVALID: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
