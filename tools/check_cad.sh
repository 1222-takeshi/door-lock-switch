#!/usr/bin/env bash
# Render the printable parts and compare their X, Y and Z dimensions in mm.
set -eu

openscad=${OPENSCAD:-openscad}
if ! command -v -- "$openscad" >/dev/null 2>&1 || [[ -d "$openscad" ]]; then
    printf 'SKIP: OpenSCAD executable "%s" is unavailable. Set OPENSCAD or install openscad on PATH.\n' "$openscad"
    exit 2
fi

repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
work_dir=$(mktemp -d "$repo_dir/.cad-check.XXXXXXXX")
trap 'rm -rf -- "$work_dir"' EXIT
export TMPDIR="$work_dir"

check_part() {
    local part=$1 source=$2 stl measurement
    shift 2
    stl="$work_dir/$part.stl"

    if ! "$openscad" --export-format binstl -o "$stl" "$@" "$repo_dir/cad/light_switch/$source"; then
        printf 'FAIL: %s (OpenSCAD render failed)\n' "$part"
        return 1
    fi
    if ! measurement=$(python3 "$repo_dir/tools/stl_bbox.py" "$stl"); then
        printf 'FAIL: %s (STL measurement failed)\n' "$part"
        return 1
    fi

    python3 - "$repo_dir/tools/cad_expected.json" "$part" "$measurement" <<'PY'
import json
from pathlib import Path
import sys

expected_path, part, measurement = sys.argv[1:]
expected = json.loads(Path(expected_path).read_text())[part]
actual = json.loads(measurement)["dimensions_mm"]
passed = len(actual) == len(expected) == 3 and all(
    abs(a - e) <= 0.15 for a, e in zip(actual, expected)
)
status = "PASS" if passed else "FAIL"
dimensions = " x ".join(f"{value:.4f}" for value in actual)
target = " x ".join(str(value) for value in expected)
print(f"{status}: {part} ({dimensions} mm, expected {target} mm ± 0.15 mm)")
sys.exit(0 if passed else 1)
PY
}

status=0
check_part wall_bracket wall_bracket.scad -D 'part="bracket"' || status=1
check_part arm_two_spoke arm_two_spoke.scad || status=1
check_part dummy_box dummy_rocker.scad -D 'part="box"' || status=1
check_part dummy_paddle dummy_rocker.scad -D 'part="paddle"' || status=1
exit "$status"
