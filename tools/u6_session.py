"""Owner-led U6 printed-rig tuning and saved-record handoff."""

from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sys

import session_recorder as core

GRAMS_TO_NEWTONS = Decimal("0.00981")
WARNING = (
    "WARNING (docs/BENCH_QUICKSTART.md U6): tools/light_servo_bench AUTO-CYCLES. "
    "The servo goes to centre at power-up and presses, alternating A and B, every 4 s. "
    "There is no pause command; the only stop is removing servo power or USB. "
    "Keep hands and cables clear. The owner controls power and the serial commands (a/b, +/-, r). "
    "Switch power off for any wiring or rig change, and use a separate regulated 5 V servo supply "
    "with a common ground, never the ESP32 5 V/VIN or 3V3 pin."
)
STOPS = (
    "Stops (docs/BENCH_QUICKSTART.md U6): a pad touching the bracket or dragging at rest, "
    "the arm hitting anything, servo stall or buzz, servo or board getting hot, binding, "
    "unexpected motion, or an ESP32 reset/brown-out. Follow the quickstart stop instructions: "
    "remove power if needed, note the supply and log, report the observation, and restore with "
    "tools/bench.sh flash-main PORT. At a prompt enter /heat, /buzz, /binding, /motion or /reset "
    "(also /contact, /drag or /stall)."
)
FAULTS = {
    "/heat": "Servo or board getting hot",
    "/buzz": "Servo stall or buzz",
    "/stall": "Servo stall or buzz",
    "/binding": "Pad or arm binding/contact",
    "/contact": "Pad touching the bracket or arm hitting something",
    "/drag": "Pad drag at rest",
    "/motion": "Unexpected servo motion",
    "/reset": "ESP32 reset or brown-out",
}
PREREQ_GATES = (
    ("printed_a", "Approved print set A is physically present and its post-print checks passed "
                  "(not just approved on paper; set B is not used without separate approval)"),
    ("assembly", "Assembly per docs/ASSEMBLY.md sections 1-4 is complete (dummy rocker, felt pads, "
                 "horn fitted at rest, layout shaft 37 mm, pads X = 10..21 mm and rest clearance), and "
                 "the A1 servo dimensions were measured and photographed (report-before-print condition; "
                 "any saved servo_packet.py report reviewed)"),
    ("servo_power", "The servo has a separate regulated 5 V supply, never the ESP32 5 V/VIN or 3V3 pin"),
    ("common_ground", "The servo supply GND is shared with the ESP32 GND"),
    ("auto_cycle", "The auto-cycle warning is acknowledged: the bench sketch auto-cycles every 4 s "
                   "with no pause command, only removing servo power or USB stops it, hands and cables "
                   "are clear, and the owner controls power and the serial commands"),
    ("power_off", "Wiring was checked with power off, and power is switched off for any wiring or rig changes"),
)
SETUP_FIELDS = (
    ("date_operator", "Date / operator"),
    ("servo", "Servo model and source (owned / cart item)"),
    ("horn", "Horn used (disc / cross / single) and screw fixing"),
    ("felt_mm", "Felt thickness on pads (mm)"),
    ("layout", "Rig layout check (shaft 37 mm from dummy face plane, pads over X = 10..21 mm right "
               "of centre): OK / adjusted note"),
)
DIRECTION = "U6.direction_a"
SIGN = "U6.upper_press_sign"
SWING = ("U6.swing_deg.upper", "U6.swing_deg.lower")
CLEARANCE = ("U6.clearance_mm.upper", "U6.clearance_mm.lower")
SCALE = ("U6.scale_g.upper", "U6.scale_g.lower")
MANUAL = "U6.manual_ok"
DRAG = "U6.pad_drag"
SUPPLY = "U6.supply"
RESET = "U6.reset_seen"
ATTACHMENTS = (
    ("U6.rig_photo", "Saved photo of the rig"),
    ("U6.clearance_photo", "Saved photo of rest clearance on both sides"),
    ("U6.scale_photo", "Saved photo of the kitchen-scale reading"),
    ("U6.video", "Saved video of 20 consecutive cycles"),
    ("U6.press_boot_log", "Saved press boot log"),
)
OUTPUTS = {"record": "U6.record", "meta": "U6.meta", "packet": "U6.packet"}
STOP_ROLE = "U6.stop.reason"


def json_value(value):
    """Emit exact Decimal readings as JSON numbers for the existing validator."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{json.dumps(k)}: {json_value(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(json_value, value)) + "]"
    return str(value) if isinstance(value, Decimal) else json.dumps(value, allow_nan=False)


class EndCollection(Exception):
    """A pause or STOP has been recorded."""


class Flow:
    def __init__(self, session, ask, say):
        self.s, self.ask, self.say = session, ask, say

    def halted(self):
        return self.s.paused or self.s.stopped

    def get(self, role):
        return self.s.answers.get(role)

    def file(self, role):
        found = [path for path, item in self.s.files.items() if item["role"] == role]
        return found[-1] if found else None

    def ask_line(self, step, label, choices=(), *, allow_blank=False):
        options = ", ".join((*choices, "/pause", "/stop"))
        try:
            raw = self.ask(f"{label} ({options}) ")
        except (EOFError, KeyboardInterrupt):
            raw = None
        if raw is None:
            self.s.pause(step)
            raise EndCollection
        raw = raw.strip()
        if raw in FAULTS:
            self.record_stop(step, FAULTS[raw])
        if raw == "/stop":
            self.s.stop(step)
            raise EndCollection
        if raw == "/pause":
            self.s.pause(step)
            raise EndCollection
        if not raw and not allow_blank:
            self.s.pause(step)
            raise EndCollection
        return raw

    def record_stop(self, step, reason):
        self.say(f"STOP. {reason}. {STOPS}")
        if STOP_ROLE not in self.s.answers:
            self.s.answer(step, STOP_ROLE, "text", reason)
        self.keep_restore_visible(step)
        if not self.s.stopped:
            self.s.stop(step)
        raise EndCollection

    def keep_restore_visible(self, step):
        # A powered-rig fault means the temporary bench sketch may be on the board.
        if self.s.restore_state in ("not_required", "confirmed"):
            self.s.restore(step, "pending")

    def confirm(self, step, role, label):
        if self.s.gates.get(role) is True:
            return
        while True:
            raw = self.ask_line(step, f"{role} · {label}", ("yes", "no"))
            if raw == "yes":
                self.s.gate(step, role, True)
                return
            if raw == "no":
                self.s.gate(step, role, False)
                self.say(f"Not confirmed: {role}. Confirm the physical setup before continuing.")
                self.s.pause(step)
                raise EndCollection
            self.say("Expected yes or no. Try again.")

    def value(self, step, role, kind, label, *, choices=(), reuse=True, positive=False, minimum=None):
        old = self.get(role)
        if reuse and old is not None:
            return old
        while True:
            raw = self.ask_line(step, f"{role} · {label}", choices)
            try:
                value = core.parse_answer(kind, raw, choices)
            except ValueError as error:
                self.say(f"{error}. Try again.")
                continue
            if value is None:
                self.s.pause(step)
                raise EndCollection
            if positive and value <= 0:
                self.say("Expected a value above zero. Try again.")
                continue
            if minimum is not None and value < minimum:
                self.say(f"Expected a value of at least {minimum}. Try again.")
                continue
            self.s.answer(step, role, kind, raw, choices=choices)
            return value

    def prerequisites(self):
        self.say(WARNING)
        self.say(STOPS)
        for key, label in PREREQ_GATES:
            self.confirm("setup", f"U6.setup.{key}", label)

    def pending_restore(self):
        if self.s.restore_state in ("not_required", "confirmed"):
            self.s.restore("setup", "pending")
        if self.s.restore_state in ("pending", "unknown"):
            self.say("Production restore pending: the owner stops the U6 bench sketch, runs "
                     "tools/bench.sh flash-main PORT with manual UPLOAD, observes [boot] then [sleep], "
                     "then records --restore confirmed. Confirm only after flash-main boot/sleep.")

    def trial_prefix(self):
        take = self.get("U6.trial.take")
        return f"U6.trial.take_{take}" if take is not None else "U6.trial"

    def trial_complete(self, prefix):
        return (self.get(f"{prefix}.complete") == "complete" and
                all(self.get(f"{prefix}.{key}") is not None
                    for key in ("trials", "toggles_ok", "double_toggles")))

    def trial_partial(self, prefix):
        return any(self.get(f"{prefix}.{key}") is not None
                   for key in ("trials", "toggles_ok", "double_toggles", "complete"))

    def trial(self):
        prefix = self.trial_prefix()
        if self.trial_complete(prefix):
            return
        if self.trial_partial(prefix):
            number = (self.get("U6.trial.take") or 0) + 1
            self.s.answer(prefix, "U6.trial.take", "integer", str(number))
            prefix = self.trial_prefix()
            self.say("The interrupted consecutive trial restarts as a whole; partial counts remain history.")
        fields = (("trials", "Cycles observed in the consecutive final run"),
                  ("toggles_ok", "Successful single toggles in that run"),
                  ("double_toggles", "Double toggles in that run"))
        for key, label in fields:
            self.value(prefix, f"{prefix}.{key}", "integer", label, reuse=False, minimum=0)
        self.s.answer(prefix, f"{prefix}.complete", "choice", "complete", choices=("complete",))

    def setup_notes(self):
        for key, label in SETUP_FIELDS:
            kind = "decimal" if key == "felt_mm" else "text"
            options = {"minimum": Decimal("0")} if key == "felt_mm" else {}
            self.value("setup", f"U6.setup.{key}", kind, label, **options)

    def derive_sign(self):
        direction = self.get(DIRECTION)
        if direction is None:
            direction = self.value("direction", DIRECTION, "choice", "Bench sketch direction A presses",
                                   choices=("upper", "lower"))
        sign = 1 if direction == "upper" else -1
        if self.get(SIGN) != sign:
            self.s.answer("direction", SIGN, "integer", str(sign))
        return direction, sign

    def tuning(self):
        self.derive_sign()
        for side, role in zip(("upper", "lower"), SWING):
            self.value("tuning", role, "decimal", f"Tuned swing, {side} (deg)", positive=True)
        for side, role in zip(("upper", "lower"), CLEARANCE):
            self.value("tuning", role, "decimal", f"Rest clearance, {side} (mm)")
        self.say("Record kitchen-scale readings in grams as taken; they are descriptive only. "
                 "Legacy 5.5 N is not a target; the validator adds ratios for review only.")
        for side, role in zip(("upper", "lower"), SCALE):
            self.value("tuning", role, "decimal", f"Kitchen-scale reading, {side} (g)", minimum=Decimal("0"))

    def final_values(self):
        manual = self.value("final", MANUAL, "choice",
                            "Manual travel at rest is normal effort and unobstructed through full travel",
                            choices=("yes", "no"))
        if manual == "no":
            self.say("Manual travel at rest is recorded as obstructed; the validator will fail this item.")
        drag = self.value("final", DRAG, "choice", "Pad drag at rest", choices=("yes", "no"))
        if drag == "yes":
            self.record_stop("final", "Pad drag at rest")
        self.value("final", SUPPLY, "choice", "Servo supply during the runs",
                   choices=("USB", "separate 5 V"))
        reset = self.value("final", RESET, "choice", "Any ESP32 reset or brown-out seen", choices=("yes", "no"))
        if reset == "yes":
            supply = self.get(SUPPLY) or "unavailable"
            self.record_stop("final", f"ESP32 reset or brown-out recorded (supply {supply})")
        self.trial()

    def attachments(self):
        for role, label in ATTACHMENTS:
            while self.file(role) is None:
                raw = self.ask_line("attach", f"{role} · {label} path (blank leaves it missing)",
                                    allow_blank=True)
                if not raw:
                    break
                try:
                    self.s.attach("attach", role, Path(raw).expanduser())
                except ValueError as error:
                    if self.s.closed:
                        raise
                    self.say(str(error))

    def record_inputs_complete(self):
        prefix = self.trial_prefix()
        if not self.trial_complete(prefix):
            return False
        roles = [f"U6.setup.{key}" for key, _ in SETUP_FIELDS]
        roles += [DIRECTION, SIGN, *SWING, *CLEARANCE, *SCALE, MANUAL, DRAG, SUPPLY, RESET]
        return all(role in self.s.answers for role in roles)

    def collect(self):
        if not self.record_inputs_complete():
            self.prerequisites()
            self.pending_restore()
            self.say("Next owner action: load the bench sketch with tools/bench.sh u6 PORT and manual UPLOAD, "
                     "then run tools/bench.sh monitor PORT. Serial keys: a/b single press, +/- swing by 2 deg, r report.")
            self.setup_notes()
            self.tuning()
            self.final_values()
        self.attachments()

    def recover_stop(self):
        reason = self.get(STOP_ROLE)
        if reason is None and self.get(DRAG) == "yes":
            reason = "Pad drag at rest"
        if reason is None and self.get(RESET) == "yes":
            supply = self.get(SUPPLY) or "unavailable"
            reason = f"ESP32 reset or brown-out recorded (supply {supply})"
        if reason is not None:
            self.say(f"STOP. {reason}. {STOPS}")
            if STOP_ROLE not in self.s.answers:
                self.s.answer("recovery", STOP_ROLE, "text", reason)
            self.keep_restore_visible("recovery")
            if not self.s.stopped:
                self.s.stop("recovery")

    def record_data(self):
        a = self.s.answers
        prefix = self.trial_prefix()
        direction = a[DIRECTION]
        sign = 1 if direction == "upper" else -1
        scale = [a[role] for role in SCALE]
        force = [grams * GRAMS_TO_NEWTONS for grams in scale]
        log = self.file("U6.press_boot_log")
        setup = {key: a[f"U6.setup.{key}"] for key, _ in SETUP_FIELDS}
        return {
            "direction_a": direction,
            "upper_press_sign": sign,
            "swing_deg": [a[role] for role in SWING],
            "clearance_mm": [a[role] for role in CLEARANCE],
            "force_n": force,
            "scale_g": scale,
            "trials": a[f"{prefix}.trials"],
            "toggles_ok": a[f"{prefix}.toggles_ok"],
            "double_toggles": a[f"{prefix}.double_toggles"],
            "manual_ok": a[MANUAL] == "yes",
            "pad_drag": a[DRAG] == "yes",
            "supply": a[SUPPLY],
            "reset_seen": a[RESET] == "yes",
            "boot_log_captured": True,
            "boot_log": str(log),
            "setup": setup,
        }

    def ready(self):
        return (self.record_inputs_complete() and
                all(self.file(role) is not None for role, _ in ATTACHMENTS))

    def packet(self):
        if not self.ready():
            return None
        data = self.record_data()
        payload = (json_value({"synthetic": self.s.mode == "synthetic", **data}) + "\n").encode()
        digest = hashlib.sha256(payload).hexdigest()
        record = next((path for path, item in self.s.files.items()
                       if item["role"] == "U6.record" and item["event"] == "output"
                       and item["sha256"] == digest), None)
        if record is None:
            record = self.s.publish("packet", "U6.record", "record.json", payload)
        meta = self.file("U6.meta")
        if meta is None:
            meta = self.s.publish_json("packet", "U6.meta", "meta.json",
                                       {"synthetic": self.s.mode == "synthetic",
                                        "photo": str(self.file("U6.rig_photo")),
                                        "video": str(self.file("U6.video"))})
        pins = [{"path": str(path), "sha256": self.s.files[path]["sha256"]}
                for path in (meta, record)]
        existing = next((path for path, item in self.s.files.items()
                         if item["role"] == "U6.packet" and item.get("inputs") == pins), None)
        if existing is None:
            existing, code = self.s.run_packet("packet", "U6.packet", meta, record)
            self.say(f"u6_packet.py exit {code}: {existing}")
        return record

    def verdict(self, report):
        """The u6_record.py exit from the saved packet (a synthetic packet always exits 4)."""
        path, code = self.file("U6.packet"), report["packets"].get("U6.packet")
        if path is None or code not in (0, 3, 4):
            return code
        if code != 4:
            return code
        match = re.search(r"u6_record\.py(?: on synthetic data)? \(exit (\d)\)",
                          (self.s.directory / path).read_text(errors="replace"))
        return int(match.group(1)) if match else None

    def report(self):
        a = self.s.answers
        prefix = self.trial_prefix()
        answers = [f"U6.setup.{key}" for key, _ in SETUP_FIELDS]
        answers += [DIRECTION, SIGN, *SWING, *CLEARANCE, *SCALE, MANUAL, DRAG, SUPPLY, RESET,
                    f"{prefix}.trials", f"{prefix}.toggles_ok", f"{prefix}.double_toggles"]
        gates = []
        if not self.s.stopped and not self.record_inputs_complete():
            gates = [f"U6.setup.{key}" for key, _ in PREREQ_GATES]
        report = self.s.report(answers=answers,
                               attachments=tuple(role for role, _ in ATTACHMENTS), gates=gates)
        for name, role in OUTPUTS.items():
            path = self.file(role)
            if path is None:
                report["missing"][role] = "missing output"
            else:
                report[name] = str(path)
        if self.s.restore_state in ("pending", "unknown"):
            report["missing"]["U6.flash_main_restored"] = "unconfirmed restore"
        if self.get(STOP_ROLE):
            report["stop_reason"] = self.get(STOP_ROLE)
        verdict = self.verdict(report)
        if verdict is not None:
            report["validator_exit"] = verdict
        # A recorded fail (3) is a complete result; invalid or incomplete (2) is not.
        if (not self.halted() and not report["missing"] and self.s.restore_state == "confirmed"
                and verdict in (0, 3)):
            report["state"] = "handoff ready"
        return report

    def run(self, *, pause=False, stop=False, restore=None):
        if self.s.mode == "synthetic":
            self.say("SYNTHETIC U6 session. Packet output is an example, not a physical result.")
        try:
            if not self.s.stopped:
                self.recover_stop()
            if restore:
                self.s.restore("restore", restore)
                if restore == "confirmed":
                    self.say("Production restore recorded. Confirm only after tools/bench.sh flash-main PORT "
                             "completed with manual UPLOAD and [boot] then [sleep] observed, monitor quit and USB removed.")
            elif not self.s.stopped:
                if stop:
                    self.s.stop()
                elif pause:
                    self.s.pause()
                else:
                    self.collect()
        except EndCollection:
            pass
        self.packet()
        return self.report()


def record_u6(session, *, pause=False, stop=False, restore=None, ask=None, notice=None):
    def console(prompt):
        print(prompt, end="", file=sys.stderr, flush=True)
        return input()

    flow = Flow(session, ask or console, notice or (lambda msg: print(msg, file=sys.stderr)))
    return flow.run(pause=pause, stop=stop, restore=restore)
