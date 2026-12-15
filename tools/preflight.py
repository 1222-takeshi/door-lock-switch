"""Stage A bench preflight: read-only report before the first upload.

  python3 tools/preflight.py [--root DIR] [--os linux|darwin] [--dev DIR]

Reports the repository commit and clean/dirty state, the bench and firmware
files, and candidate USB serial device names. Dependency-free, macOS and Linux.

It never opens, configures or writes a port, and never uploads, monitors,
compiles, fetches, pulls, installs or edits anything. The only programs run
are `git rev-parse HEAD` and `git status --porcelain` (without optional
locks). Port candidates are directory entry names only. It never selects a port: the board photo and the
explicit port stay for the person at the bench.

Exit 0: no findings (not an acceptance). Exit 1: findings. Exit 2: usage error.
Tests: python3 tools/test_preflight.py (synthetic, hosted CI).
"""

import argparse
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

FILES = ("firmware/door_lock.ino", "firmware/battery_estimator.h", "tools/bench.sh",
         "tools/light_servo_bench/light_servo_bench.ino")
SUPPORTED = ("linux", "darwin")
PORT_NAMES = {"linux": re.compile(r"tty(USB|ACM)[0-9]+$"),
              "darwin": re.compile(r"cu\.(usbserial|usbmodem|SLAB_USBtoUART|wchusbserial)")}


def run(args):
    try:
        r = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)
    return r.returncode, r.stdout


def repo_state(root, findings, lines):
    git = ["git", "-C", str(root), "--no-optional-locks", "-c", "core.fsmonitor=false"]
    if not shutil.which("git"):
        rc, out = None, ""
    else:
        rc, out = run(git + ["rev-parse", "HEAD"])
    if rc != 0:
        lines.append("commit     : unknown (git missing or not a git checkout)")
        findings.append("repository commit could not be read")
    else:
        lines.append(f"commit     : {out.strip()}")
        rc, out = run(git + ["status", "--porcelain"])
        changed = [x for x in (out or "").splitlines() if x.strip()]
        if rc != 0:
            lines.append("worktree   : unknown")
            findings.append("worktree state could not be read")
        elif changed:
            lines.append(f"worktree   : dirty ({len(changed)} paths)")
            findings.append(f"worktree is dirty ({len(changed)} paths); builds would not match the commit")
        else:
            lines.append("worktree   : clean")
    for f in FILES:
        if (root / f).is_file():
            lines.append(f"present    : {f}")
        else:
            lines.append(f"missing    : {f}")
            findings.append(f"missing file {f}")


def ports(os_name, dev, lines, unconfirmed):
    try:
        names = sorted(e.name for e in os.scandir(dev) if PORT_NAMES[os_name].match(e.name))
    except OSError:
        lines.append(f"ports      : {dev} not listable")
        unconfirmed.append(f"ports: {dev} could not be listed")
        return
    lines.append(f"ports      : {len(names)} candidate name(s) in {dev} (listed only; none opened or selected)")
    lines.extend(f"candidate  : {Path(dev) / n}" for n in names)
    by_id = Path(dev) / "serial/by-id"
    try:
        links = sorted(os.scandir(by_id), key=lambda e: e.name) if os_name == "linux" else []
    except OSError:
        links = []
    for e in links:
        target = os.path.basename(os.readlink(e.path)) if e.is_symlink() else "?"
        lines.append(f"by-id      : {e.name} -> {target}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read-only Stage A preflight (opens no port).")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--os", default=platform.system().lower())
    ap.add_argument("--dev", default="/dev", help="directory whose entry names are listed (default /dev)")
    a = ap.parse_args(argv)
    if a.os not in SUPPORTED:
        print(f"preflight: unsupported OS {a.os!r} (linux or darwin)", file=sys.stderr)
        return 2
    root = Path(a.root).resolve()
    findings, unconfirmed, lines = [], [], [f"host os    : {a.os}", f"repo root  : {root}"]
    confirm = ["board identity: send photos of both board faces and markings (docs/BENCH_WIRING.md)",
               "port: name the board's port explicitly for each upload; this tool never selects one"]
    repo_state(root, findings, lines)
    ports(a.os, a.dev, lines, unconfirmed)
    print("Stage A preflight (read-only: no port opened; nothing uploaded, compiled, installed, fetched or edited)")
    print("\nOBSERVED")
    print("\n".join(lines))
    print("\nFINDINGS: " + ("none" if not findings else str(len(findings))))
    print("".join(f"- {f}\n" for f in findings), end="")
    print("\nUNCONFIRMED (not readable from existing files; not findings)")
    print("".join(f"- {u}\n" for u in unconfirmed) or "- none\n", end="")
    print("\nSTILL TO CONFIRM (not established by this tool)")
    print("".join(f"- {c}\n" for c in confirm), end="")
    print("\nRESULT: " + ("no findings (not an acceptance)" if not findings else "findings present (not an acceptance)"))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
