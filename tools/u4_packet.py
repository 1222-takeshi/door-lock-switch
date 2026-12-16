"""Print a U4 record packet from a saved UTF-8 JSON file.

  python3 tools/u4_packet.py record.json

Use the U4 record format in docs/BENCH_QUICKSTART.md with an additional
top-level boolean `synthetic`. Set it to true for examples. A record with
`SYNTHETIC` in its first KiB cannot be labelled synthetic=false.

Exit 0 means pass, 1 conditional, 2 invalid, 3 fail, and 4 synthetic example.
The current bands come from u4_current.py. Photo references and any
production firmware restoration confirmation are operator-supplied.
"""

import argparse
from decimal import Decimal, DecimalException
import json
from pathlib import Path
import subprocess
import sys


ANALYZER = Path(__file__).resolve().with_name("u4_current.py")
BANDS = {0: "PASS", 1: "CONDITIONAL", 3: "FAIL"}
CONFIGURATIONS = (
    ("a", "Board alone"),
    ("b", "Divider restored"),
    ("c", "FET + servo restored, servo unpowered"),
)


def unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"duplicate JSON field {name}")
        result[name] = value
    return result


def packet(path):
    if not path.is_file():
        raise ValueError(f"record must be a saved file: {path}")
    data = path.read_bytes()
    try:
        record = json.loads(data.decode("utf-8"), parse_int=Decimal, parse_float=Decimal,
                            parse_constant=Decimal, object_pairs_hook=unique_object)
    except json.JSONDecodeError as error:
        raise ValueError(f"invalid JSON: {error}") from error
    if not isinstance(record, dict) or not isinstance(record.get("synthetic"), bool):
        raise ValueError("record must be a JSON object with a boolean synthetic field")
    synthetic = record["synthetic"]
    if not synthetic and b"SYNTHETIC" in data[:1024]:
        raise ValueError("record says SYNTHETIC but synthetic=false")

    run = subprocess.run([sys.executable, "-I", "-X", "utf8", str(ANALYZER), "-"],
                         input=data, capture_output=True, timeout=60)
    if run.returncode not in BANDS:
        detail = run.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"u4_current.py exited {run.returncode}: {detail}")

    outcome = ("SYNTHETIC example. No physical result is established."
               if synthetic else BANDS[run.returncode] + " (recorded steady current)")
    lines = ["U4 record packet", f"Outcome: {outcome}", f"Record: {json.dumps(str(path))}", "",
             "Wiring, photo references, and any restoration confirmation are operator-supplied."]
    for key, label in CONFIGURATIONS:
        row = record[key]
        if key == "c" and row == "not built":
            lines.extend(["", "c. Not built"])
            continue
        lines.extend(["", f"{key}. {label}", f"  supply_v: {row['supply_v']} V"])
        for field in ("wiring", "photo", "supply_path", "meter", "meter_range", "led", "ldo"):
            if field in row:
                lines.append(f"  {field}: {json.dumps(row[field])}")

    if isinstance(record.get("timer"), dict):
        restored = json.dumps(record["timer"]["flash_main_restored"])
        lines.extend(["", f"  flash_main_restored: {restored} (operator confirmation)"])

    heading = "Synthetic example analysis" if synthetic else "Recorded current analysis"
    lines.extend(["", f"{heading} (u4_current.py exit {run.returncode})", ""])
    print("\n".join(lines) + run.stdout.decode("utf-8"), end="")
    return 4 if synthetic else run.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("record", type=Path, help="saved U4 JSON record")
    args = parser.parse_args()
    try:
        return packet(args.record)
    except (OSError, ValueError, DecimalException, RecursionError, subprocess.SubprocessError) as error:
        parser.exit(2, f"INVALID: {error}\n")


if __name__ == "__main__":
    sys.exit(main())
