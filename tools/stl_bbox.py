#!/usr/bin/env python3
"""Report binary STL dimensions in mm and volumes in mm³ as JSON."""

import argparse
import json
import math
from pathlib import Path
import struct
import tempfile


TRIANGLE = struct.Struct("<12fH")


def measure(path):
    with path.open("rb") as stl:
        header = stl.read(84)
        if len(header) != 84:
            raise ValueError("incomplete binary STL header")
        count, = struct.unpack_from("<I", header, 80)
        if count == 0 or path.stat().st_size != 84 + count * TRIANGLE.size:
            raise ValueError("invalid binary STL triangle count or file size")

        lower = [math.inf] * 3
        upper = [-math.inf] * 3
        signed_volume = 0.0
        for index in range(count):
            record = TRIANGLE.unpack(stl.read(TRIANGLE.size))
            vertices = (record[3:6], record[6:9], record[9:12])
            if index == 0:
                origin = vertices[0]
            for vertex in vertices:
                for axis, coordinate in enumerate(vertex):
                    if not math.isfinite(coordinate):
                        raise ValueError("non-finite vertex coordinate")
                    lower[axis] = min(lower[axis], coordinate)
                    upper[axis] = max(upper[axis], coordinate)

            # Sum signed tetrahedra for consistently wound, closed meshes.
            a, b, c = ([v - o for v, o in zip(vertex, origin)] for vertex in vertices)
            signed_volume += (
                a[0] * (b[1] * c[2] - b[2] * c[1])
                + a[1] * (b[2] * c[0] - b[0] * c[2])
                + a[2] * (b[0] * c[1] - b[1] * c[0])
            ) / 6.0

    dimensions = [hi - lo for lo, hi in zip(lower, upper)]
    return {
        "dimensions_mm": dimensions,
        "volume_mm3": abs(signed_volume),
        "bbox_volume_mm3": dimensions[0] * dimensions[1] * dimensions[2],
    }


def report(path):
    return json.dumps(measure(path))


def self_test():
    vertices = [
        (2, 3, 5), (12, 3, 5), (12, 23, 5), (2, 23, 5),
        (2, 3, 35), (12, 3, 35), (12, 23, 35), (2, 23, 35),
    ]
    faces = [
        (0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
        (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
    ]
    repo_dir = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix=".stl-self-test-", dir=repo_dir) as temp:
        path = Path(temp) / "box.stl"
        with path.open("wb") as stl:
            stl.write(struct.pack("<80sI", b"Self-test box", 2 * len(faces)))
            for a, b, c, d in faces:
                for i, j, k in ((a, b, c), (a, c, d)):
                    stl.write(TRIANGLE.pack(
                        0, 0, 0, *vertices[i], *vertices[j], *vertices[k], 0
                    ))
        result = json.loads(report(path))

    for actual, expected in zip(result["dimensions_mm"], (10, 20, 30)):
        assert math.isclose(actual, expected, rel_tol=0, abs_tol=0.01), result
    for key in ("volume_mm3", "bbox_volume_mm3"):
        assert math.isclose(result[key], 6000, rel_tol=0, abs_tol=0.01), result
    print("PASS: binary STL self-test (10 x 20 x 30 mm, 6000 mm³)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("stl", nargs="?", type=Path, help="binary STL file")
    mode.add_argument("--self-test", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        self_test()
    else:
        try:
            print(report(args.stl))
        except (OSError, ValueError, struct.error) as error:
            parser.exit(1, f"{args.stl}: {error}\n")


if __name__ == "__main__":
    main()
