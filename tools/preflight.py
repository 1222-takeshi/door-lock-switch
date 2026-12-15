"""Stage A bench preflight: read-only report before the first upload.

  python3 tools/preflight.py [--root DIR] [--os linux|darwin]

Reports the repository commit and clean/dirty state and the bench and
firmware files. Dependency-free, macOS and Linux.

It never opens, configures or writes a port, and never uploads, monitors,
compiles, fetches, pulls, installs or edits anything. The only programs run
are `git rev-parse HEAD` and `git status --porcelain` (without optional
locks). It never selects a port: the board photo and the explicit port stay
for the person at the bench.

Exit 0: no findings (not an acceptance). Exit 1: findings. Exit 2: usage error.
Tests: python3 tools/test_preflight.py (synthetic, hosted CI).
"""

import argparse
from pathlib import Path
import platform
import shutil
import subprocess
import sys

FILES = ("firmware/door_lock.ino", "firmware/battery_estimator.h", "tools/bench.sh",
         "tools/light_servo_bench/light_servo_bench.ino")
SUPPORTED = ("linux", "darwin")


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


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read-only Stage A preflight (opens no port).")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--os", default=platform.system().lower())
    a = ap.parse_args(argv)
    if a.os not in SUPPORTED:
        print(f"preflight: unsupported OS {a.os!r} (linux or darwin)", file=sys.stderr)
        return 2
    root = Path(a.root).resolve()
    findings, lines = [], [f"host os    : {a.os}", f"repo root  : {root}"]
    confirm = ["board identity: send photos of both board faces and markings (docs/BENCH_WIRING.md)",
               "port: name the board's port explicitly for each upload; this tool never selects one"]
    repo_state(root, findings, lines)
    print("Stage A preflight (read-only: no port opened; nothing uploaded, compiled, installed, fetched or edited)")
    print("\nOBSERVED")
    print("\n".join(lines))
    print("\nFINDINGS: " + ("none" if not findings else str(len(findings))))
    print("".join(f"- {f}\n" for f in findings), end="")
    print("\nSTILL TO CONFIRM (not established by this tool)")
    print("".join(f"- {c}\n" for c in confirm), end="")
    print("\nRESULT: " + ("no findings (not an acceptance)" if not findings else "findings present (not an acceptance)"))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
