"""Print the read-only Stage B checklist from docs/BENCH_WIRING.md.

Each flag records a human confirmation. Nothing is probed, opened or written;
the tool cannot know the physical state of the bench.
"""

import argparse
import sys

RESUME_NOTE = (
    "Confirmations are per run: after any interruption (power loss, USB replug, port change,\n"
    "session restart) re-inspect the bench and pass every flag again; earlier runs do not carry over."
)

ITEMS = (
    ("u2-pass", "Stage A (U2) passed"),
    ("production-restored", "Production firmware restored; boot and sleep verified"),
    ("power-off-rewiring", "USB unplugged and external power disconnected before rewiring"),
    ("resistors", "10 kOhm GPIO35 to GND and 10 kOhm GPIO36 to 3.3 V; A jumper removed"),
    ("button", "Normally open button between GPIO33 and 3.3 V"),
    ("servo-leads", "GPIO14 to servo signal; servo V+ only to the separate regulated 5 V output"),
    ("common-ground", "Servo, supply and ESP32 grounds joined"),
    ("external-5v-off", "External 5 V servo supply is OFF"),
    ("photo-review", "Wiring photographed and remote review completed"),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for flag, text in ITEMS:
        parser.add_argument(f"--{flag}", action="store_true", help=text)
    raw = sys.argv[1:]
    args = parser.parse_args(raw)
    dupes = sorted({t for t in raw if raw.count(t) > 1})
    if dupes:
        parser.error("repeated flag(s): " + ", ".join(dupes) + "; give each confirmation once")
    pending = 0
    for flag, text in ITEMS:
        if getattr(args, flag.replace("-", "_")):
            print(f"CONFIRMED (reported): {text}")
        else:
            pending += 1
            print(f"PENDING: --{flag}: {text}")
    print(RESUME_NOTE)
    print("Never connect external 5 V to ESP32 5V/VIN/3V3 or feed the servo from 3.3 V.")
    if pending:
        print(f"NOT READY: {pending} confirmation(s) missing. Do not proceed.")
        return 2
    print("All supplied confirmations present. They are operator reports, "
          "not verified by this tool.")
    print("Keep servo power OFF and wait for explicit instructions before U3.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
