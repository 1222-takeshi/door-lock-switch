"""Owner-led U5 battery ADC calibration and saved-record handoff."""

from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import session_recorder as core
from u5_packet import TOL, candidate_pairs, paired_adc_cal, valid_build_value

POINTS = ("4.0", "4.5", "5.0", "5.5", "6.0", "6.6")
FIELDS = (("pack_v", "pack input V (meter)"), ("pin_v", "GPIO34 pin V (meter)"),
          ("serial1", "[u5] volts= reading 1"), ("serial2", "[u5] volts= reading 2"),
          ("serial3", "[u5] volts= reading 3"))
SETUP_GATES = (("divider", "The actual divider is fitted (R_TOP supply+ to GPIO34, R_BOT GPIO34 to GND)"),
               ("ground", "GND is shared before the adjustable supply is connected"),
               ("power", "USB powers the ESP32 and the adjustable supply feeds the divider input"))
SETUP = (("r_top_ohm", "Measured R_TOP out of circuit (ohm)"), ("r_bot_ohm", "Measured R_BOT out of circuit (ohm)"),
         ("meter_model", "Meter model"), ("supply_model", "Adjustable supply model"))
BUILD = (("adc_cal", "ADC_CAL"), ("divider_ratio", "DIVIDER_RATIO"))
ROUNDS = ("round1", "round2")
OUTPUTS = {"round1_csv": "U5.round1.csv", "round1_calc": "U5.round1.calc",
           "round2_csv": "U5.round2.csv", "round2_calc": "U5.round2.calc",
           "meta": "U5.meta", "packet": "U5.packet"}
PIN_STOP = Decimal("3.3")
STOPS = ("Stops (docs/BENCH_QUICKSTART.md U5): pin voltage above 3.3 V, no [u5] lines (enter none at a serial prompt), "
         "or RESULT: FAIL. Report available tables, follow the quickstart stop instructions and restore with flash-main.")
SAME_SETUP = "To reuse saved points, confirm the same divider and build. Start a fresh U5 run if you cannot restore them."


def gate_role(rnd, key):
    return f"U5.{'setup' if rnd == 'round1' else rnd}.{key}"


class Flow:
    def __init__(self, session, ask, say):
        self.s, self.ask, self.say = session, ask, say

    def halted(self):
        return self.s.paused or self.s.stopped

    def file(self, role):
        found = [path for path, item in self.s.files.items() if item["role"] == role]
        return found[-1] if found else None

    def confirm(self, step, role, label):
        if self.s.gates.get(role) is True:
            return True
        while True:
            try:
                raw = self.ask(f"{label}? (yes, no, /pause, /stop) ").strip()
            except (EOFError, KeyboardInterrupt):
                raw = "/pause"
            if raw == "/stop":
                self.s.stop(step)
                return False
            if raw == "yes":
                self.s.gate(step, role, True)
                return True
            if raw in ("no", "/pause"):
                if raw == "no":
                    self.s.gate(step, role, False)
                    self.say(f"Not confirmed: {role}. " + SAME_SETUP)
                self.s.pause(step)
                return False

    def value(self, step, role, kind, label, *, reuse=True, ask=None):
        old = self.s.answers.get(role)
        if reuse and old is not None and (kind == "text" or old > 0):
            return old
        while True:
            try:
                value = self.s.prompt(step, role, kind, label, ask=self.ask if ask is None else ask)
            except ValueError as error:
                if self.halted():
                    raise
                self.say(f"{error}. Try again.")
                continue
            if value is None or kind == "text" or value > 0:
                return value
            self.say("Expected a positive number. Try again.")

    def setup(self):
        for key, label in SETUP:
            value = self.value("setup", f"U5.setup.{key}", "decimal" if key.endswith("ohm") else "text", label)
            if value is None:
                if not self.halted():
                    self.s.pause("setup")
                return False
        return self.photo()

    def photo(self):
        role = "U5.setup.wiring_photo"
        while not self.file(role):
            try:
                raw = self.ask("Saved wiring photo path (blank leaves it missing, /pause, /stop) ").strip()
            except (EOFError, KeyboardInterrupt):
                raw = "/pause"
            if raw in ("/pause", "/stop"):
                (self.s.pause if raw == "/pause" else self.s.stop)("setup")
                return False
            if not raw:
                break
            try:
                self.s.attach("setup", role, Path(raw).expanduser())
            except ValueError as error:
                self.say(error)
        return True

    def point(self, rnd, point):
        role = f"U5.{rnd}.point_{point}"
        if role in self.s.answers:
            return

        def ask_serial(prompt):
            raw = self.ask(prompt)
            if raw.strip() == "none":
                self.s.answer(rnd, f"{role}.no_u5", "choice", "observed", choices=("observed",))
                self.say("STOP: no [u5] lines. " + STOPS)
                return "/stop"
            return raw

        self.say(f"{rnd}: set the supply for the {point} V point. Press EN once for each serial reading.")
        for name, label in FIELDS:
            serial = name.startswith("serial")
            if serial:
                label += " (enter none if there are no [u5] lines)"
            value = self.value(rnd, f"{role}.{name}", "decimal", f"{rnd} {point} V: {label}", reuse=False,
                               ask=ask_serial if serial else None)
            if self.halted():
                return
            if value is None:
                self.say(f"{role} is incomplete. It is asked again in full on resume.")
                self.s.pause(rnd)
                return
            if name == "pin_v" and value > PIN_STOP:
                self.say("STOP: pin voltage above 3.3 V. Check the divider and supply. " + STOPS)
                self.s.stop(rnd)
                return
        self.s.answer(rnd, role, "choice", "complete", choices=("complete",))

    def complete(self, rnd):
        return all(f"U5.{rnd}.point_{point}" in self.s.answers for point in POINTS)

    def confirm_build(self, rnd, pairs):
        def matches(cal, ratio):
            want = paired_adc_cal(pairs, ratio) if pairs else cal
            return want is not None and abs(cal - want) <= TOL

        roles = [f"U5.{rnd}.{key}" for key, _ in BUILD]
        previous = [self.s.answers.get(role) for role in roles]
        reuse = all(value is None or valid_build_value(value) for value in previous)
        if reuse and None not in previous:
            reuse = matches(*previous)
        if not reuse and any(role.startswith(f"U5.{rnd}.point_") for role in self.s.answers):
            self.say("Saved readings use different build constants. Start a fresh U5 run to collect new points.")
            self.s.pause(rnd)
            return False
        build = []
        for role, (_, label) in zip(roles, BUILD):
            value = self.value(rnd, role, "decimal", f"{label} printed by the {rnd} build", reuse=reuse)
            if not valid_build_value(value):
                if not self.halted():
                    if value is not None:
                        self.say(f"{label} is outside the bench.sh u5 build range of 0.5–5.")
                    self.s.pause(rnd)
                return False
            build.append(value)
        if not matches(*build):
            self.say("The verification build must use the round-1 candidate for its DIVIDER_RATIO. "
                     "Confirm the build constants on resume.")
            self.s.pause(rnd)
            return False
        return self.confirm(rnd, f"U5.{rnd}.build", f"The {rnd} build with ADC_CAL {build[0]} and DIVIDER_RATIO {build[1]} "
                            "is running and the divider is unchanged")

    def measure(self, rnd, instruction, pairs):
        for key, label in SETUP_GATES:
            if not self.confirm(rnd, gate_role(rnd, key), f"{rnd}: {label}"):
                return False
        if rnd == "round1" and not self.setup():
            return False
        if self.s.restore_state in ("not_required", "confirmed"):
            self.s.restore(rnd, "pending")
            self.say("Production restore pending: re-flash with tools/bench.sh flash-main PORT after U5.")
        self.say(instruction)
        if not self.confirm_build(rnd, pairs):
            return False
        self.say(STOPS)
        for point in POINTS:
            self.point(rnd, point)
            if self.halted():
                return False
        return True

    def collect(self, rnd, instruction, pairs=()):
        if self.file(f"U5.{rnd}.csv"):
            return True
        if not self.complete(rnd) and not self.measure(rnd, instruction, pairs):
            return False
        rows = ["meter_pack_v,adc_pin_v,serial1,serial2,serial3"]
        rows += [",".join(format(self.s.answers[f"U5.{rnd}.point_{point}.{name}"], "f") for name, _ in FIELDS)
                 for point in POINTS]
        if self.s.mode == "synthetic":
            rows.insert(0, "# SYNTHETIC session example, not a measurement.")
        self.s.publish(rnd, f"U5.{rnd}.csv", f"{rnd}.csv", ("\n".join(rows) + "\n").encode())
        return True

    def read(self, path):
        with core.saved_file(self.s.directory / path, single_link=True) as source:
            data = source.read()
        item = self.s.files[path]
        if hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise ValueError(f"{item['role']} changed after it was committed")
        return data

    def saved_calc(self, rnd):
        saved = self.file(f"U5.{rnd}.calc")
        if saved:
            text = self.read(saved).decode("utf-8")
            return int(text.split("\n", 1)[0].split()[-1]), text
        return None

    def calc(self, rnd, *args):
        """Run bench.sh u5-calc on the committed round CSV, keeping exit and input hash."""
        saved = self.saved_calc(rnd)
        if saved:
            return saved
        csv = self.file(f"U5.{rnd}.csv")
        data = self.read(csv)
        digest = self.s.files[csv]["sha256"]
        tool = core.checked_path(self.s.checkout / "tools" / "bench.sh")
        run = subprocess.run(["sh", str(tool), "u5-calc", "-", *args], input=data, cwd=self.s.directory,
                             env=core.OFFLINE_ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        text = f"u5-calc exit {run.returncode}\ninput {csv} sha256 {digest}\n\n" + run.stdout.decode("utf-8")
        self.s.publish(rnd, f"U5.{rnd}.calc", f"{rnd}-calc.txt", text.encode())
        return run.returncode, text

    def recover_stop(self):
        """Honor a committed stop observation even if its STOP event was interrupted."""
        for rnd, stop_code in (("round1", 4), ("round2", 3)):
            for point in POINTS:
                role = f"U5.{rnd}.point_{point}"
                if self.s.answers.get(f"{role}.pin_v", PIN_STOP) > PIN_STOP:
                    self.say("STOP: saved pin voltage above 3.3 V. Check the divider and supply. " + STOPS)
                    self.s.stop(rnd)
                    return
                if f"{role}.no_u5" in self.s.answers:
                    self.say("STOP: saved observation of no [u5] lines. " + STOPS)
                    self.s.stop(rnd)
                    return
            saved = self.saved_calc(rnd)
            if saved and saved[0] == stop_code:
                self.say(saved[1])
                self.say(STOPS)
                self.s.stop(rnd)
                return

    def rounds(self):
        a = self.s.answers
        if (self.file("U5.round1.csv") and any(
                f"U5.setup.{key}" not in a or (key.endswith("ohm") and a[f"U5.setup.{key}"] <= 0)
                for key, _ in SETUP) and not self.setup()):
            return
        if not self.collect("round1", "Next: tools/bench.sh u5 PORT, then tools/bench.sh monitor PORT."):
            return
        fmt = lambda role: format(a[role], "f")
        code, text = self.calc("round1", "--cal", fmt("U5.round1.adc_cal"), "--ratio", fmt("U5.round1.divider_ratio"),
                               "--rtop", fmt("U5.setup.r_top_ohm"), "--rbot", fmt("U5.setup.r_bot_ohm"))
        self.say(text)
        if code == 4:
            self.say(STOPS)
            self.s.stop("round1")
        if code != 0:
            return
        pairs = candidate_pairs(text, a["U5.round1.divider_ratio"])
        candidate = pairs[0][1]
        if candidate is None:
            self.say("No ADC_CAL candidate in the round1 calculator output.")
            return
        instruction = f"Next: tools/bench.sh u5 PORT --cal {candidate}"
        instruction += f"\nKeep DIVIDER_RATIO {fmt('U5.round1.divider_ratio')}. Pass it with --ratio if the tracked value differs."
        if len(pairs) > 1:
            ratio, cal = pairs[1]
            instruction += f"\nFor the measured ratio, use tools/bench.sh u5 PORT --cal {cal} --ratio {ratio}"
        instruction += "\nThen run tools/bench.sh monitor PORT and remeasure all six points."
        if not self.collect("round2", instruction, pairs):
            return
        code, text = self.calc("round2", "--verify", "--cal", fmt("U5.round2.adc_cal"),
                               "--ratio", fmt("U5.round2.divider_ratio"))
        self.say(text)
        if code == 3:
            self.say(STOPS)
            self.s.stop("round2")

    def packet(self):
        if self.file("U5.packet") or not all(map(self.file, ("U5.round1.csv", "U5.round2.csv", "U5.setup.wiring_photo"))):
            return
        a, csvs = self.s.answers, [self.file(f"U5.{rnd}.csv") for rnd in ROUNDS]
        meta = self.file("U5.meta")
        if not meta:
            if any(f"U5.setup.{key}" not in a for key, _ in SETUP):
                return
            data = {"schema": "u5-packet/1", "wiring_photo": str(self.file("U5.setup.wiring_photo")),
                    "initial_csv_sha256": self.s.files[csvs[0]]["sha256"],
                    "verify_csv_sha256": self.s.files[csvs[1]]["sha256"]}
            data.update((key, a[f"U5.setup.{key}"]) for key in ("meter_model", "supply_model"))
            data.update((key, a[f"U5.setup.{key}"]) for key in ("r_top_ohm", "r_bot_ohm"))
            for name, rnd in (("initial", "round1"), ("verify", "round2")):
                data.update((f"{name}_{key}", a[f"U5.{rnd}.{key}"]) for key, _ in BUILD)
            data["synthetic"] = self.s.mode == "synthetic"
            # Emit decimal tokens directly so the packet's Decimal parser gets the journal values.
            fields = [f"  {json.dumps(key)}: {str(value) if isinstance(value, Decimal) else json.dumps(value)}"
                      for key, value in data.items()]
            meta = self.s.publish("packet", "U5.meta", "meta.json", ("{\n" + ",\n".join(fields) + "\n}\n").encode())
        report, code = self.s.run_packet("packet", "U5.packet", meta, *csvs)
        self.say(f"u5_packet.py exit {code}: {report}")

    def run(self, *, pause=False, stop=False, restore=None):
        if self.s.mode == "synthetic":
            self.say("SYNTHETIC U5 session. Calculator results are examples.")
        if not self.s.stopped:
            self.recover_stop()
        if restore:
            self.s.restore("restore", restore)
        elif not self.s.stopped:
            if stop:
                self.s.stop()
            elif pause:
                self.s.pause()
            else:
                had_both_rounds = all(self.file(f"U5.{rnd}.csv") or self.complete(rnd) for rnd in ROUNDS)
                self.rounds()
                if had_both_rounds and not self.halted():
                    self.photo()
        self.packet()
        return self.report()

    def report(self):
        answers = [f"U5.setup.{key}" for key, _ in SETUP]
        gates = []
        for rnd in ROUNDS:
            answers += [f"U5.{rnd}.{key}" for key, _ in BUILD] + [f"U5.{rnd}.point_{p}" for p in POINTS]
            if not self.s.stopped and not self.file(f"U5.{rnd}.csv") and not self.complete(rnd):
                gates += [gate_role(rnd, key) for key, _ in SETUP_GATES]
                gates.append(f"U5.{rnd}.build")
        report = self.s.report(answers=answers, attachments=("U5.setup.wiring_photo",), gates=gates)
        for key, _ in SETUP:
            role = f"U5.setup.{key}"
            if key.endswith("ohm") and role in self.s.answers and self.s.answers[role] <= 0:
                report["missing"][role] = "missing positive measurement"
        for name, role in OUTPUTS.items():
            path = self.file(role)
            if path is None:
                report["missing"][role] = "missing output"
            else:
                report[name] = str(path)
        if self.s.restore_state in ("pending", "unknown"):
            report["missing"]["U5.flash_main_restored"] = "unconfirmed restore"
        packet_pass = 4 if self.s.mode == "synthetic" else 0
        if (not self.halted() and not report["missing"] and self.s.restore_state == "confirmed"
                and report["packets"].get("U5.packet") == packet_pass):
            report["state"] = "handoff ready"
        return report


def record_u5(session, *, pause=False, stop=False, restore=None, ask=None, notice=None):
    def console(prompt):
        print(prompt, end="", file=sys.stderr, flush=True)
        return input()

    flow = Flow(session, ask or console, notice or (lambda msg: print(msg, file=sys.stderr)))
    return flow.run(pause=pause, stop=stop, restore=restore)
