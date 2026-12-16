"""Stage A session checklist: read-only, prints to stdout (docs/BENCH_WIRING.md, section A).

  python3 tools/stage_a_checklist.py [--root DIR] [--os linux|darwin] [--dev DIR]
      [--confirm photo|board|gpio35-gnd|no-servo]... [--port NAME]

Reuses the findings of tools/preflight.py (loaded by file path, so its checks stay
single-source) and lists the confirmations the documents require before the first
upload: photos of both board faces, board identity, GPIO35 jumpered directly to GND
with USB unplugged, nothing else connected (no servo, no external supply), and an
explicitly named port. Nothing here can be established by this tool: a confirmation
counts only when the person at the bench passes it on the command line, and the
output says "READY" only when every confirmation is given and preflight has no
findings. It never opens or selects a port (--port is echoed as text), never runs
arduino-cli, uploads, installs or modifies files; like preflight it only runs
`git rev-parse HEAD` and `git status --porcelain`.

Exit 0: ready (all confirmed, no findings). Exit 1: not ready. Exit 2: usage error (including repeated --port or duplicate --confirm).
Tests: python3 tools/test_stage_a_checklist.py (synthetic).
"""

import argparse
import importlib.util
from pathlib import Path
import platform
import sys

CONFIRMATIONS = {
    "photo": "photos of both faces of the ESP32 board and its markings were sent and reviewed",
    "board": "board model and pin labels (GPIO35, GND) identified from those photos",
    "gpio35-gnd": "USB unplugged; GPIO35 jumpered directly to GND (door reads open)",
    "no-servo": "nothing else connected: no servo, no external supply, no other wiring",
}


def load_preflight():
    spec = importlib.util.spec_from_file_location("preflight", Path(__file__).resolve().with_name("preflight.py"))
    previous = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True  # Keep the read-only checklist from creating __pycache__.
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:  # unimportable: reported as a finding, never silently skipped
        return None
    finally:
        sys.dont_write_bytecode = previous


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read-only Stage A session checklist (opens no port).")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--os", default=platform.system().lower())
    ap.add_argument("--dev", default="/dev")
    ap.add_argument("--confirm", action="append", default=[], choices=sorted(CONFIRMATIONS))
    ap.add_argument("--port", default="", help="port name the person at the bench states (text only)")
    raw = list(sys.argv[1:] if argv is None else argv)
    a = ap.parse_args(raw)
    # Repeats are ambiguous (argparse keeps only the last --port): reject instead of guessing.
    if len(a.confirm) != len(set(a.confirm)) or sum(t == "--port" or t.startswith("--port=") for t in raw) > 1:
        ap.error("duplicate --confirm value or repeated --port; give each once")
    pf = load_preflight()
    findings, unconfirmed, lines = [], [], []
    if pf is None:
        findings.append("tools/preflight.py could not be imported; run it directly")
    elif a.os not in pf.SUPPORTED:
        print(f"stage_a_checklist: unsupported OS {a.os!r} (linux or darwin)", file=sys.stderr)
        return 2
    else:
        root = Path(a.root).resolve()
        pf.repo_state(root, findings, lines)
        pf.toolchain(a.os, root, lines, findings, unconfirmed)
        pf.ports(a.os, a.dev, lines, unconfirmed)
    given = set(a.confirm)
    port = a.port.strip()
    bad_port = ""
    if port and (port.upper() == "PORT" or not port.isprintable()):
        # The guide's placeholder or control characters (which could forge checklist lines) are not a named port.
        bad_port = "placeholder PORT" if port.upper() == "PORT" else "control characters"
        port = ""
    missing = [k for k in CONFIRMATIONS if k not in given]
    if not port:
        missing.append("port")
    print("Stage A session checklist (read-only: no port opened; nothing uploaded, compiled, installed or edited)")
    print("\nPREFLIGHT OBSERVED")
    print("\n".join(lines) or "- unavailable")
    print("\nPREFLIGHT FINDINGS: " + ("none" if not findings else str(len(findings))))
    print("".join(f"- {f}\n" for f in findings), end="")
    if unconfirmed:
        print("\nPREFLIGHT UNCONFIRMED\n" + "".join(f"- {u}\n" for u in unconfirmed), end="")
    print("\nCONFIRMATIONS (given by the person at the bench; this tool cannot check them)")
    for k, text in CONFIRMATIONS.items():
        print(f"[{'x' if k in given else ' '}] {k}: {text}")
    print(f"[{'x' if port else ' '}] port: " + (f"{port} (named by you; not opened or verified)" if port
                                              else (f"not named ({bad_port} given); " if bad_port else "not named; ") + "pass --port NAME for each upload"))
    print("\nResumed after an interruption (power loss, USB replug, port change, session restart)? Re-inspect the bench and pass every\nconfirmation and --port again; earlier runs do not carry over.")
    ready = not findings and not missing
    if ready:
        print("\nRESULT: READY for U2 per docs/BENCH_WIRING.md (all confirmations given, no findings; not an acceptance)")
    else:
        why = [f"{len(findings)} preflight finding(s)"] if findings else []
        print("\nRESULT: NOT READY" + (": " + "; ".join(why + ["unconfirmed: " + ", ".join(missing)] * bool(missing))))
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main())
