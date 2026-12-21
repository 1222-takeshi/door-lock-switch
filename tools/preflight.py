"""Stage A bench preflight: read-only report before the first upload.

  python3 tools/preflight.py [--root DIR] [--os linux|darwin] [--dev DIR]

Reports the repository commit and clean/dirty state, the bench and firmware
files, the toolchain as far as existing files show it, and candidate USB
serial device names. Dependency-free, macOS and Linux.

It never opens, configures or writes a port, and never uploads, monitors,
compiles, fetches, pulls, installs or edits anything. The only programs run
are `git rev-parse HEAD` and `git status --porcelain` (without optional
locks). arduino-cli is never run, not even `version`: its presence is a PATH
lookup, and core/library versions come from reading files it installed
(arduino-cli 1.6 docs: configuration, platform and library specifications).
Missing toolchain components are FINDINGS. Unreadable toolchain version or
configuration details are UNCONFIRMED. Port candidates are directory entry
names only. It never selects a port: the board photo and the explicit port
stay for the person at the bench.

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

FILES = ("firmware/door_lock.ino", "firmware/battery_estimator.h", "firmware/light_press.h", "tools/bench.sh",
         "tools/light_servo_bench/light_servo_bench.ino")
SUPPORTED = ("linux", "darwin")
# arduino-cli 1.6 defaults for directories.data and directories.user.
DEFAULT_DIRS = {"linux": (".arduino15", "Arduino"), "darwin": ("Library/Arduino15", "Documents/Arduino")}
PORT_NAMES = {"linux": re.compile(r"tty(USB|ACM)[0-9]+$"),
              "darwin": re.compile(r"cu\.(usbserial|usbmodem|SLAB_USBtoUART|wchusbserial)")}


def read_text(path, limit=65536):
    """Regular files only: a device or FIFO named here is never opened."""
    try:
        if not os.path.isfile(path):
            return None
        with open(path, "rb") as f:
            return f.read(limit).decode("utf-8", "replace")
    except OSError:
        return None


def config_dirs(text):
    """directories.data/user from a block-style YAML config; others ignored."""
    found, inside = {}, False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            inside = line.split("#")[0].strip() == "directories:"
            continue
        m = re.match(r"\s+(data|user):\s*(.+?)\s*$", line) if inside else None
        if m:
            found[m.group(1)] = m.group(2).split(" #")[0].strip().strip("'\"")
    return found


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


def toolchain(os_name, root, lines, findings, unconfirmed):
    env, home = os.environ, Path(os.environ.get("HOME") or "~").expanduser()
    cli = shutil.which("arduino-cli") or shutil.which(str(home / ".local/bin/arduino-cli"))
    lines.append("arduino-cli: " + (f"found at {cli} (not run; version not read)" if cli else "not found"))
    if cli:
        unconfirmed.append("arduino-cli: version not read (CLI is never run)")
    else:
        findings.append("arduino-cli: not found on PATH or in ~/.local/bin")
    dirs = {k: (home / d, "default") for k, d in zip(("data", "user"), DEFAULT_DIRS[os_name])}
    cfg = env.get("ARDUINO_CONFIG_FILE") or str(Path(env.get("ARDUINO_DIRECTORIES_DATA") or dirs["data"][0])
                                                / "arduino-cli.yaml")
    text = read_text(cfg)
    found = config_dirs(text or "")
    if text is None:
        lines.append(f"cli config : none read ({cfg})")
        if env.get("ARDUINO_CONFIG_FILE") or os.path.lexists(cfg):
            unconfirmed.append(f"directories config {cfg} could not be read")
    else:
        lines.append(f"cli config : {cfg} (directories read: {', '.join(sorted(found)) or 'none'})")
        if not found and "directories" in text:
            unconfirmed.append(f"directories in {cfg} not readable by this tool; defaults assumed")
    for key in ("data", "user"):
        var = "ARDUINO_DIRECTORIES_" + key.upper()
        if env.get(var):
            dirs[key] = (Path(env[var]), "env " + var)
        elif key in found:
            dirs[key] = (Path(found[key]), "config")
        lines.append(f"{key} dir   : {dirs[key][0]} ({dirs[key][1]})")
    data_d, user_d = dirs["data"][0], dirs["user"][0]
    verified = dict(re.findall(r"^VERIFIED_(CORE|SERVO)=(\S+)$", read_text(root / "tools/bench.sh") or "", re.M))
    core_dir = data_d / "packages/esp32/hardware/esp32"
    try:
        cores = sorted(e.name for e in os.scandir(core_dir) if (core_dir / e.name / "platform.txt").is_file())
    except OSError:
        cores = []
    servos = []
    try:
        libs = sorted(e.name for e in os.scandir(user_d / "libraries"))
    except OSError:
        libs = []
    for lib in libs:
        props = read_text(user_d / "libraries" / lib / "library.properties") or ""
        kv = dict(re.findall(r"^[^\S\n]*(name|version)[^\S\n]*=[^\S\n]*(.*?)[^\S\n]*$", props, re.M))
        if kv.get("name") == "ESP32Servo":
            servos.append(kv.get("version") or "version not stated")
    for label, got, key, where in (("esp32 core ", cores, "CORE", core_dir),
                                    ("ESP32Servo ", servos, "SERVO", user_d / "libraries")):
        note = f" (verified with {verified[key]})" if key in verified else ""
        lines.append(f"{label}: {', '.join(got) if got else 'not found in ' + str(where)}{note}")
        if not got:
            findings.append(f"{label.strip()}: no installed copy found in {where}")
    if "version not stated" in servos:
        unconfirmed.append("ESP32Servo: version not stated in library.properties")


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
               "port: name the board's port explicitly for each upload; this tool never selects one",
               "toolchain versions: names and properties files are not a working install; U1 still decides"]
    repo_state(root, findings, lines)
    toolchain(a.os, root, lines, findings, unconfirmed)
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
