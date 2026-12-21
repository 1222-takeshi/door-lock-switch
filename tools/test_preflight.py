"""Synthetic tests for tools/preflight.py: logging git and arduino-cli shims,
temporary repos, fake HOME and /dev, and an audit hook that records every
file open and process start the tool makes."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parent / "preflight.py"
REAL_GIT = shutil.which("git")
FILES = ("firmware/door_lock.ino", "firmware/battery_estimator.h", "firmware/light_press.h", "tools/bench.sh",
         "tools/light_servo_bench/light_servo_bench.ino")
# Runs the tool under an audit hook; the log file is opened before the hook.
AUDIT = """import json, os, runpy, sys
log, ev = open(os.environ["AUDIT_LOG"], "w"), []
def hook(name, args):
    if name == "open":
        ev.append([name, str(args[0]), str(args[1]), args[2] if isinstance(args[2], int) else 0])
    elif name.startswith(("subprocess.", "os.exec", "os.spawn", "os.posix_spawn", "os.system", "os.fork", "pty.")):
        ev.append([name, repr(args)])
sys.addaudithook(hook)
sys.argv = sys.argv[1:]
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
finally:
    json.dump(ev, log)
    log.close()
"""
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def snapshot(top, skip):
    out = {}
    for d, _, names in os.walk(top):
        for n in names:
            p = os.path.join(d, n)
            if p in skip:
                continue
            st = os.lstat(p)
            data = Path(p).read_bytes() if os.path.isfile(p) and not os.path.islink(p) else b""
            out[p] = (st.st_mtime_ns, st.st_size, hashlib.sha256(data).hexdigest())
    return out


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo, self.home = self.tmp / "repo", self.tmp / "home"
        self.bin, self.log, self.dev = self.tmp / "bin", self.tmp / "calls.log", self.tmp / "dev"
        self.audit = self.tmp / "audit.json"
        for d in (self.repo, self.home, self.bin, self.dev):
            d.mkdir()
        (self.bin / "git").write_text(f'#!/bin/sh\nprintf "git %s\\n" "$*" >>"$MOCK_LOG"\nexec "{REAL_GIT}" "$@"\n')
        (self.bin / "git").chmod(0o755)
        for f in FILES:
            (self.repo / f).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / f).write_text("x\n")
        env = dict(self.env(), GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "init"]):
            subprocess.run([REAL_GIT, "-C", str(self.repo)] + args, env=env, check=True)
        self.head = subprocess.run([REAL_GIT, "-C", str(self.repo), "rev-parse", "HEAD"], env=env,
                                   capture_output=True, text=True, check=True).stdout.strip()

    def env(self, **extra):
        env = dict(PATH=str(self.bin), HOME=str(self.home), MOCK_LOG=str(self.log), GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(self.tmp.resolve()))
        env.update(extra)
        return env

    def run_tool(self, os_name="linux", **extra):
        self.log.write_text("")
        self.audit.write_text("[]")
        skip = (str(self.log), str(self.audit))
        before = snapshot(self.tmp, skip)
        r = subprocess.run([sys.executable, "-I", "-B", "-c", AUDIT, str(TOOL), "--root", str(self.repo),
                            "--os", os_name, "--dev", str(self.dev)],
                           env=self.env(AUDIT_LOG=str(self.audit), **extra), capture_output=True, text=True, timeout=30)
        self.assertEqual(before, snapshot(self.tmp, skip), "files changed under the test tree")
        allowed = {f"git -C {self.repo} --no-optional-locks -c core.fsmonitor=false {c}"
                   for c in ("rev-parse HEAD", "status --porcelain")}
        for call in self.log.read_text().splitlines():
            self.assertIn(call, allowed)
        self.events = json.loads(self.audit.read_text())
        for ev in self.events:
            if ev[0] == "open":
                self.assertFalse(ev[1].startswith(str(self.dev)), f"opened under fake /dev: {ev}")
                if ev[1] != os.devnull:  # subprocess.DEVNULL for git's stdin
                    self.assertIn(ev[2], ("r", "rb", "None"), ev)
                    self.assertEqual(ev[3] & WRITE_FLAGS, 0, ev)
            else:
                self.assertEqual(ev[0], "subprocess.Popen", ev)
                self.assertRegex(ev[1], r"^\('git', \['git', ", ev)
        return r.returncode, r.stdout + r.stderr

    def shim_cli(self):
        cli = self.bin / "arduino-cli"
        cli.write_text('#!/bin/sh\nprintf "arduino-cli %s\\n" "$*" >>"$MOCK_LOG"\nmkdir -p "$HOME/.arduino15"\n')
        cli.chmod(0o755)
        return cli

    def put(self, rel, text):
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def make_toolchain_fixture(self, data=".arduino15", user="Arduino"):
        cli = self.shim_cli()
        self.put(f"{data}/packages/esp32/hardware/esp32/4.0.0/platform.txt", "name=ESP32 Arduino\n")
        self.put(f"{user}/libraries/ESP32Servo/library.properties", "name=ESP32Servo\nversion=3.2.1\n")
        return cli

    def test_complete_clean(self):
        self.make_toolchain_fixture()
        rc, out = self.run_tool()
        self.assertEqual(rc, 0, out)
        for s in (self.head, "worktree   : clean", "present    : tools/bench.sh",
                  "FINDINGS: none", "STILL TO CONFIRM", "board identity", "never selects one", "not an acceptance"):
            self.assertIn(s, out)

    def test_dirty_missing_files_and_no_repo(self):
        self.make_toolchain_fixture()
        (self.repo / "firmware/door_lock.ino").write_text("changed\n")
        (self.repo / "notes.txt").write_text("new\n")
        rc, out = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn("worktree   : dirty (2 paths)", out)
        (self.repo / "tools/bench.sh").unlink()
        rc, out = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn("missing    : tools/bench.sh", out)
        shutil.rmtree(self.repo / ".git")
        rc, out = self.run_tool()
        self.assertEqual(rc, 1, out)
        self.assertIn("commit     : unknown", out)

    def test_unsupported_os_and_no_port_code(self):
        rc, out = self.run_tool("windows")
        self.assertEqual(rc, 2, out)
        src = TOOL.read_text()
        for word in ("termios", "fcntl", "serial.", "os.open", "socket"):
            self.assertNotIn(word, src)

    def test_missing_toolchain_components_are_findings(self):
        rc, out = self.run_tool()
        self.assertEqual(rc, 1, out)
        findings, unconfirmed = out.split("\nFINDINGS: ", 1)[1].split("\nUNCONFIRMED", 1)
        self.assertEqual(findings.splitlines()[0], "3", out)
        for st in ("- arduino-cli: not found", "- esp32 core: no installed copy found",
                   "- ESP32Servo: no installed copy found"):
            self.assertIn(st, findings)
        self.assertIn("\n- none\n", unconfirmed)
        self.assertIn(f"data dir   : {self.home}/.arduino15 (default)", out)
        self.assertFalse((self.home / ".arduino15").exists())

    def test_toolchain_read_from_files_without_running_cli(self):
        cli = self.make_toolchain_fixture()
        (self.repo / "tools/bench.sh").write_text("VERIFIED_CORE=4.0.0\nVERIFIED_SERVO=3.2.1\n")
        subprocess.run([REAL_GIT, "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-qam", "pins"], env=self.env(), check=True)
        self.put(".arduino15/packages/esp32/hardware/esp32/3.3.0/platform.txt", "name=ESP32 Arduino\n")
        self.put("Arduino/libraries/Other/library.properties", "name=Other\nversion=9.9.9\n")
        rc, out = self.run_tool()
        self.assertEqual(rc, 0, out)
        for st in (f"arduino-cli: found at {cli} (not run; version not read)", "esp32 core : 3.3.0, 4.0.0 (verified with 4.0.0)",
                   "ESP32Servo : 3.2.1 (verified with 3.2.1)",
                   "UNCONFIRMED (not readable from existing files; not findings)\n- arduino-cli: version not read"):
            self.assertIn(st, out)
        self.assertNotIn("arduino-cli", self.log.read_text())
        self.assertIn(["open", str(self.repo / "tools/bench.sh"), "r"], [e[:3] for e in self.events])

    def test_darwin_layout_config_and_env_override(self):
        self.shim_cli()
        data, user = self.tmp / "data", self.tmp / "user"
        self.put("Library/Arduino15/arduino-cli.yaml", f"board_manager:\n  additional_urls: []\n"
                 f"directories:\n  data: {data}  # moved\n  user: '{user}'\n")
        (data / "packages/esp32/hardware/esp32/4.0.0").mkdir(parents=True)
        (data / "packages/esp32/hardware/esp32/4.0.0/platform.txt").write_text("x\n")
        (self.home / "Documents/Arduino/libraries/ESP32Servo").mkdir(parents=True)
        (self.home / "Documents/Arduino/libraries/ESP32Servo/library.properties").write_text(
            "name=ESP32Servo\nversion=\nauthor=Example\n")
        rc, out = self.run_tool("darwin", ARDUINO_DIRECTORIES_USER=str(self.home / "Documents/Arduino"))
        self.assertEqual(rc, 0, out)
        for st in (f"data dir   : {data} (config)", "user dir   : " + str(self.home / "Documents/Arduino") +
                   " (env ARDUINO_DIRECTORIES_USER)", "esp32 core : 4.0.0", "ESP32Servo : version not stated"):
            self.assertIn(st, out)
        self.assertIn("- ESP32Servo: version not stated in library.properties", out.split("\nUNCONFIRMED", 1)[1])
        self.put("Library/Arduino15/arduino-cli.yaml", "{directories: {data: /elsewhere}}\n")
        rc, out = self.run_tool("darwin")
        self.assertEqual(rc, 1, out)
        self.assertIn("not readable by this tool; defaults assumed", out.split("\nUNCONFIRMED", 1)[1])
        self.assertNotIn("arduino-cli ", self.log.read_text())

    def test_ports_zero_one_many_listed_never_opened(self):
        self.make_toolchain_fixture()
        self.make_toolchain_fixture("Library/Arduino15", "Documents/Arduino")
        rc, out = self.run_tool()
        self.assertIn("ports      : 0 candidate name(s)", out)
        os.mkfifo(self.dev / "ttyUSB0")  # opening a FIFO would block until the timeout
        rc, out = self.run_tool()
        self.assertIn("ports      : 1 candidate name(s)", out)
        self.assertIn(f"candidate  : {self.dev}/ttyUSB0", out)
        rc, out = self.run_tool(ARDUINO_CONFIG_FILE=str(self.dev / "ttyUSB0"))  # a device is not read as config
        self.assertEqual(rc, 0, out)
        self.assertIn(f"cli config : none read ({self.dev}/ttyUSB0)", out)
        self.assertIn("could not be read", out.split("\nUNCONFIRMED", 1)[1])
        for n in ("ttyACM1", "ttyS0", "cu.usbserial-0001", "cu.usbmodem14101", "tty.usbserial-0001", "cu.Bluetooth"):
            os.mkfifo(self.dev / n)
        (self.dev / "serial/by-id").mkdir(parents=True)
        os.symlink("../../ttyUSB0", self.dev / "serial/by-id/usb-Silicon_Labs_CP2102-if00-port0")
        rc, out = self.run_tool()
        self.assertIn("ports      : 2 candidate name(s)", out)
        self.assertIn("by-id      : usb-Silicon_Labs_CP2102-if00-port0 -> ttyUSB0", out)
        self.assertNotIn("ttyS0", out)
        rc, out = self.run_tool("darwin")
        self.assertIn("ports      : 2 candidate name(s)", out)
        for n in ("cu.usbserial-0001", "cu.usbmodem14101"):
            self.assertIn(f"candidate  : {self.dev}/{n}", out)
        self.assertNotIn("tty.usbserial", out)
        self.assertNotIn("by-id", out)
        self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
