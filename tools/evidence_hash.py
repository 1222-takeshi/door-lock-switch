"""Copy a bench evidence index, adding sha256 only where an artifact has none.

The input index is validated first with evidence_index.py's own checks (files,
existing pins, analyzers). Nothing is written if it is invalid. Statuses, paths,
kinds and labels are copied unchanged; existing pins are kept as they are. The
output must be a new file next to the index and is never overwritten.
See docs/EVIDENCE_INDEX.md."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import evidence_index as ei


def fill(index, base):
    """Return (new index, number of hashes added). Assumes index validated."""
    added = 0
    units = {}
    for unit, entry in index["units"].items():
        arts = []
        for art in entry["artifacts"]:
            if "sha256" in art:
                arts.append(art)
                continue
            digest = hashlib.sha256((base / ei.relative_path(art["path"])).read_bytes()).hexdigest()
            new = {}
            for key, value in art.items():
                new[key] = value
                if key == "path":
                    new["sha256"] = digest
            arts.append(new)
            added += 1
        units[unit] = {**entry, "artifacts": arts}
    return {**index, "units": units}, added


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", help="UTF-8 JSON evidence index to read")
    parser.add_argument("--out", required=True, type=Path,
                        help="new index file in the same directory as the input; never overwritten")
    args = parser.parse_args()
    try:
        path = Path(args.index).resolve()
        base = path.parent
        out = Path(args.out)
        if out.parent.resolve() != base:
            raise ValueError("--out must be in the same directory as the index (artifact paths are relative to it)")
        index = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=ei.unique_object)
        errors, _ = ei.validate(index, base)
        if not errors:
            for unit, entry in index["units"].items():
                for art in entry["artifacts"]:
                    if "sha256" in art and art["sha256"] is None:
                        errors.append(f"{unit} artifact {art['path']!r}: sha256 is null; remove it or give a hash")
        if errors:
            print(*(f"INVALID: {e}" for e in errors), sep="\n")
            print("Refused: no output written.")
            return 2
        new, added = fill(index, base)
        errors, _ = ei.validate(new, base)  # files must still match what was hashed
        if errors:
            print(*(f"INVALID: {e}" for e in errors), sep="\n")
            print("Refused: no output written.")
            return 2
        try:
            with open(out, "x", encoding="utf-8") as handle:
                try:
                    handle.write(json.dumps(new, indent=2) + "\n")
                except BaseException:
                    handle.close()
                    out.unlink()
                    raise
        except FileExistsError:
            raise ValueError(f"output already exists, not overwritten: {out}")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"INVALID: {error}")
        print("Refused: no output written.")
        return 2
    print(f"Wrote {out}: added {added} sha256 value(s); existing pins, statuses and paths unchanged.")
    print("Re-run tools/evidence_index.py on it for the index verdict; this tool sets no status or criteria.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
