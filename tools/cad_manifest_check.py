"""Read-only consistency check: PRINTING.md set A table vs CAD sources and checker.

  python3 tools/cad_manifest_check.py [--root DIR]

Compares, for print set A: part sizes vs tools/cad_expected.json, the source
file and part= name vs the SCAD files and tools/check_cad.sh, the footprint /
height column vs the size under the stated rotation, and layer height vs
cad/light_switch/README.md. Nothing is edited; it is not an approval or an
acceptance criterion. Exit 0 ok, 1 mismatch, 2 setup error.
"""
import argparse
import json
from pathlib import Path
import re
import sys

ROWS = {"A1": "wall_bracket", "A2": "arm_two_spoke", "A3": "dummy_box", "A4": "dummy_paddle"}


def nums(text):
    return [float(v) for v in re.findall(r"\d+(?:\.\d+)?", text)]


def check(root):
    """Return (errors, mismatches)."""
    errs, bad = [], []
    try:
        md = (root / "cad/light_switch/PRINTING.md").read_text(encoding="utf-8")
        expected = json.loads((root / "tools/cad_expected.json").read_text())
        sh = (root / "tools/check_cad.sh").read_text(encoding="utf-8")
        readme = (root / "cad/light_switch/README.md").read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        return [f"cannot read input: {exc}"], []
    sizes, sources = {}, {}
    for m in re.finditer(r"^\| (A\d) \| [^|]+\| `([^`]+)`(?: \(`([^`]+)`\))? \| ([^|]+)\|", md, re.M):
        sources[m[1]] = (m[2], m[3])
        sizes[m[1]] = nums(m[4])
    rot = {}
    for m in re.finditer(r"^\| (A\d) \| ([XY]) ([+-])90 \|[^|]*\|[^|]*\|[^|]*\| ([^|]+)\|", md, re.M):
        rot[m[1]] = (m[2], nums(m[4]))
    for row, part in ROWS.items():
        if row not in sizes or part not in expected or row not in rot:
            errs.append(f"{row}: table row or expected entry not found")
            continue
        size, (axis, foot) = sizes[row], rot[row]
        if size != [float(v) for v in expected[part]]:
            bad.append(f"{row}: manifest size {size} != cad_expected.json {part} {expected[part]}")
        x, y, z = size
        want = [x, z, y] if axis == "X" else [z, y, x]
        if foot != want:
            bad.append(f"{row}: footprint/height {foot} != {want} from size under rotation {axis}")
        src, name = sources[row]
        path = root / "cad/light_switch" / src
        if not path.is_file():
            bad.append(f"{row}: source {src} missing")
        elif name and not re.search(r'part\s*==\s*"%s"' % re.escape(name), path.read_text(encoding="utf-8")):
            bad.append(f"{row}: part={name} not selectable in {src}")
        call = re.search(r"check_part %s (\S+)(?: -D 'part=\"(\w+)\"')?" % part, sh)
        if not call:
            bad.append(f"{row}: {part} not in check_cad.sh")
        elif call[1] != src or (call[2] or None) != name:
            bad.append(f"{row}: check_cad.sh uses {call[1]}/{call[2]}, manifest {src}/{name}")
    layer = re.search(r"^\| Layer height \| ([\d.]+) mm", md, re.M)
    tb = re.search(r"^\| Top / bottom layers \| (\d+) / (\d+) \(([\d.]+) mm\)", md, re.M)
    rl = re.search(r"PLA, ([\d.]+) mm layers", readme)
    if not (layer and tb and rl):
        errs.append("layer height / top-bottom / README layer text not found")
    else:
        if layer[1] != rl[1]:
            bad.append(f"layer height {layer[1]} mm != cad README {rl[1]} mm")
        if tb[1] != tb[2] or abs(int(tb[1]) * float(layer[1]) - float(tb[3])) > 1e-9:
            bad.append(f"top/bottom {tb[1]}/{tb[2]} x {layer[1]} mm != {tb[3]} mm")
    return errs, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    errs, bad = check(ap.parse_args().root)
    for line in errs:
        print("ERROR:", line)
    for line in bad:
        print("MISMATCH:", line)
    if errs:
        return 2
    print(f"{'FAIL' if bad else 'OK'}: {len(bad)} mismatch")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
