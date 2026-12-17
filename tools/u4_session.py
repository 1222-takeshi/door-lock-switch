"""Owner-led U4 observations and saved-record handoff."""

from decimal import Decimal
import hashlib
import json
import sys

from session_recorder import parse_answer
from u4_current import STEADY_FAIL_ABOVE_MA


CONFIGURATIONS = {
    "a": "Board alone with the divider, servo-power FET and servo removed",
    "b": "Board plus the GPIO34 battery divider connected to the supply",
    "c": "Divider, GPIO27 servo-power FET and servo connected with the servo's own 5 V supply off",
}
INPUTS = ("GPIO35 has its 10 kOhm pull-down and is jumpered LOW to GND, GPIO36 has its "
          "10 kOhm pull-up to 3.3 V, GPIO33/32 are idle and the lock side is disconnected")
USB = ("With USB still unplugged, switch off the pin supply and physically disconnect it "
       "from the board and meter before connecting USB")
PIN = "Quit the monitor and unplug USB before connecting the pin supply through the meter"
SETUP_FIELDS = {
    "wiring": "Wiring description",
    "supply_path": "Board supply pin (5 V/VIN or 3V3) and any regulator or diode in the path",
    "supply_v": "Measured supply voltage at the board (V)",
    "meter": "Meter model",
    "meter_range": "Sensitive current range used (resolving 0.01 mA)",
}
FAULTS = {
    "/wake": "Unexpected wake during steady observation ([boot], [timer] or current burst)",
    "/fuse": "Meter fuse blown",
    "/unsettled": "Reading never settles",
}


class EndCollection(Exception):
    """A pause or STOP has been recorded."""


def json_value(value):
    """Emit exact Decimal readings as JSON numbers for the existing validator."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{json.dumps(k)}: {json_value(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(json_value, value)) + "]"
    return str(value) if isinstance(value, Decimal) else json.dumps(value, allow_nan=False)


class U4:
    def __init__(self, session, ask, notice):
        self.session = session
        self.ask = ask
        self.notice = notice
        self.gates = set()

    def get(self, role):
        return self.session.answers.get(role)

    def record_stop(self, step, reason):
        self.notice(f"STOP. {reason}. Follow the U4 quickstart and report the observation.")
        self.session.answer(step, "U4.stop.reason", "text", reason)
        self.session.stop(step)

    def read(self, step, label, choices=(), *, restore=False):
        options = (*choices, "/pause") if restore else (*choices, "/pause", "/stop")
        try:
            raw = self.ask(f"{label} ({', '.join(options)}) ")
        except (EOFError, KeyboardInterrupt):
            raw = None
        raw = raw.strip() if raw is not None else "/pause"
        if not restore and raw in FAULTS:
            self.record_stop(step, FAULTS[raw])
            raise EndCollection
        if not restore and (raw == "/high" or raw.startswith("/high ")):
            entered = raw.removeprefix("/high").strip()
            try:
                value = parse_answer("decimal", entered)
                if value is None or value <= STEADY_FAIL_ABOVE_MA:
                    raise ValueError
            except ValueError:
                self.notice(f"Enter /high followed by the steady reading above {STEADY_FAIL_ABOVE_MA} mA")
                self.pause(step)
            self.session.answer(step, "U4.stop.current_ma", "decimal", entered)
            self.record_stop(step, f"{step} measured {value} mA, above {STEADY_FAIL_ABOVE_MA} mA")
            raise EndCollection
        if not restore and raw == "/stop":
            self.session.stop(step)
            raise EndCollection
        if raw == "/pause":
            self.pause(step)
        return raw

    def pause(self, step):
        if not self.session.stopped:
            self.session.pause(step)
        raise EndCollection

    def answer(self, role, label, *, kind="text", choices=(), minimum=None, positive=False,
               current=False, default=""):
        raw = self.read(role, f"{role} · {label}", choices) or default
        try:
            value = parse_answer(kind, raw, choices)
            if value is not None and positive and value <= 0:
                raise ValueError("Expected a value above zero")
            if value is not None and minimum is not None and value < minimum:
                raise ValueError(f"Expected a value of at least {minimum}")
        except ValueError as error:
            self.notice(f"{role}: {error}")
            value = None
        if value is None:
            self.pause(role)
        self.session.answer(role, role, kind, raw, choices=choices)
        if current and value > STEADY_FAIL_ABOVE_MA:
            self.record_stop(role, f"{role} measured {value} mA, above {STEADY_FAIL_ABOVE_MA} mA")
            raise EndCollection
        return value

    def saved_answer(self, role, label, **options):
        value = self.get(role)
        return self.answer(role, label, **options) if value is None else value

    def gate(self, role, label, *, restart=False):
        choices = ("yes", "no", "restart") if restart else ("yes", "no")
        self.gates.add(role)
        raw = self.read(role, f"{role} · {label}", choices)
        self.session.gate(role, role, raw == "yes")
        if raw == "restart" and restart:
            self.gates.remove(role)
            return False
        if raw != "yes":
            self.pause(role)
        return True

    def artifact(self, role, event):
        return next((p for p, item in reversed(self.session.files.items())
                     if item["role"] == role and item["event"] == event), None)

    def photo(self, role):
        if self.artifact(role, "attachment") is None:
            raw = self.read(role, f"{role} · Path to saved configuration photo")
            try:
                if raw:
                    self.session.attach(role, role, raw)
                    return
            except ValueError as error:
                if self.session.closed:
                    raise
                self.notice(str(error))
            self.pause(role)

    def config_prefix(self, name):
        base = f"U4.{name}"
        take = self.get(f"{base}.take")
        return f"{base}.take_{take}" if take is not None else base

    def window(self, prefix):
        attempt = self.get(f"{prefix}.window")
        roles = [f"{prefix}.window_{attempt}.readings_ma.{minute}" for minute in range(1, 6)]
        return attempt, roles, [self.get(role) for role in roles]

    def steady(self, name):
        prefix = self.config_prefix(name)
        transition = f"{PIN}. Confirm supply off for changes to configuration {name}"
        has_setup = self.get(f"{prefix}.wiring") is not None
        reuse = ". Confirm the saved setup still applies or enter restart to record a fresh configuration"
        if not self.gate(f"{prefix}.transition", transition + (reuse if has_setup else ""), restart=has_setup):
            base = f"U4.{name}"
            self.session.answer(base, f"{base}.take", "integer", str((self.get(f"{base}.take") or 0) + 1))
            prefix = self.config_prefix(name)
            self.gate(f"{prefix}.transition", transition)
        self.gate(f"{prefix}.setup", f"Confirm production 6 h build and {CONFIGURATIONS[name]}. Confirm {INPUTS}. "
                  "Keep USB out and start on the meter's high range or with the meter bypassed")
        for field, label in SETUP_FIELDS.items():
            options = {"kind": "decimal", "positive": True} if field == "supply_v" else {}
            self.saved_answer(f"{prefix}.{field}", label, **options)
        self.photo(f"{prefix}.photo")
        for field, label in (("led", "On-board power LED state or unreadable"),
                             ("ldo", "LDO/regulator marking or unreadable")):
            self.saved_answer(f"{prefix}.{field}", label, default="unreadable")
        attempt, _, samples = self.window(prefix)
        if None in samples:
            self.gate(f"{prefix}.settled", "Confirm board booted and slept, waited at least 1 minute, "
                      "then switched to the sensitive range. Start a fresh five-minute observation")
            self.session.answer(prefix, f"{prefix}.window", "integer", str((attempt or 0) + 1))
            _, roles, _ = self.window(prefix)
            for minute, role in enumerate(roles, start=1):
                self.answer(role, f"Minute {minute} reading (mA)", kind="decimal", minimum=0, current=True)
        shape = self.saved_answer(f"{prefix}.steady_type", "Report a steady value or low/high range",
                                  kind="choice", choices=("steady", "range"))
        if shape == "steady":
            self.saved_answer(f"{prefix}.steady_ma", "Steady current (mA)", kind="decimal", minimum=0, current=True)
        else:
            low = self.saved_answer(f"{prefix}.steady_low_ma", "Low end (mA)", kind="decimal", minimum=0, current=True)
            self.saved_answer(f"{prefix}.steady_high_ma", "High end (mA)", kind="decimal", minimum=low, current=True)

    def configuration_data(self, name, missing):
        prefix = self.config_prefix(name)
        row = {field: self.get(f"{prefix}.{field}") for field in SETUP_FIELDS}
        shape = self.get(f"{prefix}.steady_type")
        fields = ("steady_low_ma", "steady_high_ma") if shape == "range" else ("steady_ma",)
        current = [self.get(f"{prefix}.{field}") for field in fields]
        if shape is None:
            missing[f"U4.{name}.steady_type"] = "missing answer"
        for field, value in [*row.items(), *zip(fields, current)]:
            if value is None:
                missing[f"U4.{name}.{field}"] = "missing answer"
        row["steady_ma"] = current if shape == "range" else current[0]
        _, _, row["readings_ma"] = self.window(prefix)
        if None in row["readings_ma"]:
            for minute in range(1, 6):
                missing[f"U4.{name}.readings_ma.{minute}"] = "missing complete sample window"
        photo = self.artifact(f"{prefix}.photo", "attachment")
        if photo is None:
            missing[f"U4.{name}.photo"] = "missing attachment"
        else:
            self.session.report(attachments=(f"{prefix}.photo",))
            row["photo"] = str(photo)
        for field in ("led", "ldo"):
            value = self.get(f"{prefix}.{field}")
            if value and value != "unreadable":
                row[field] = value
        return row

    def restore(self):
        for label in (f"Restore · {USB}. Confirm supply off and physically disconnected before USB",
                      "Restore · With USB only, run flash-main with manual UPLOAD, observe [boot] then [sleep], "
                      "quit the monitor and remove USB. Confirm all done"):
            if self.read("restore", label, ("yes", "no"), restore=True) != "yes":
                self.pause("restore")
        self.session.restore("U4.timer.flash_main_restored", "confirmed")

    def timer_result(self):
        choice = self.get("U4.timer.choice")
        if choice in ("skipped", "not measurable"):
            return choice
        if self.get("U4.timer.observation") == "not measurable":
            return "not measurable"
        duration = self.get("U4.timer.duration_s")
        if duration is not None:
            return dict(configuration=self.get("U4.timer.configuration"), peak_ma=self.get("U4.timer.peak_ma"),
                        duration_s=duration)
        return None

    def timer(self):
        choice = self.saved_answer("U4.timer.choice", "Optional timer peak after steady measurements",
                                   kind="choice", choices=("skipped", "not measurable", "measure"))
        if (choice == "measure" and self.timer_result() is None and self.get("U4.timer.configuration")
                and self.session.restore_state == "confirmed"):
            choice = self.answer("U4.timer.choice", "Production was restored after an incomplete timer attempt. "
                                 "Record its outcome or choose measure to retry",
                                 kind="choice", choices=("skipped", "not measurable", "measure"))
        if choice == "measure" and self.timer_result() is None:
            last = "b" if self.get("U4.c.choice") == "not built" else "c"
            self.gate("U4.timer.usb_transition", f"Use configuration {last} with no rewiring and any servo supply off. "
                      f"{USB}. Confirm this transition and that {INPUTS}")
            self.session.restore("timer", "pending")
            self.session.answer("timer", "U4.timer.configuration", "choice", last, choices=("b", "c"))
            self.gate("U4.timer.temporary_sleep", "With USB only, use bench.sh u2 for the temporary 60 s build "
                      "and type UPLOAD manually. Confirm [sleep] in the monitor")
            self.gate("U4.timer.pin_transition", f"{PIN}. Keep configuration {last} and any servo supply off. "
                      "Confirm USB out, pin supply through the meter and first sleep observed")
            result = self.answer("U4.timer.observation", "Timer peak captured or not measurable",
                                 kind="choice", choices=("measured", "not measurable"))
            if result == "measured":
                self.answer("U4.timer.peak_ma", "Timer peak (mA)", kind="decimal", positive=True)
                self.answer("U4.timer.duration_s", "Timer wake duration (s)", kind="decimal", positive=True)
        if self.session.restore_state in ("pending", "unknown"):
            self.restore()

    def collect(self):
        self.notice("Follow docs/BENCH_QUICKSTART.md#u4---deep-sleep-current-about-30-45-min. "
                    f"During steady observation stop for a current above {STEADY_FAIL_ABOVE_MA} mA (/high VALUE), unexpected wake "
                    "(/wake), blown fuse (/fuse) or a reading that never settles (/unsettled).")
        if not self.get("U4.setup.checked"):
            self.gate("U4.setup.production", f"Check that {INPUTS}. Confirm the production 6 h build and observed "
                      "[boot] then [sleep] with USB only and no pin supply. Owner runs tools/bench.sh flash-main PORT "
                      "with manual UPLOAD if needed")
            self.session.answer("setup", "U4.setup.checked", "choice", "yes", choices=("yes",))
        for name in CONFIGURATIONS:
            if name == "c" and self.saved_answer("U4.c.choice", "FET circuit measured or absent",
                                                 kind="choice", choices=("measured", "not built")) == "not built":
                break
            missing = {}
            self.configuration_data(name, missing)
            if missing:
                self.steady(name)
        self.timer()

    def recovered_stop(self):
        # A reading or fault may have been committed immediately before interruption.
        reason = self.get("U4.stop.reason")
        if self.get("U4.stop.current_ma") is not None:
            return reason or f"Steady current measured {self.get('U4.stop.current_ma')} mA"
        for role, value in self.session.answers.items():
            if (role.startswith(("U4.a.", "U4.b.", "U4.c.")) and isinstance(value, Decimal)
                    and (".readings_ma." in role or role.endswith((".steady_ma", ".steady_low_ma", ".steady_high_ma")))
                    and value > STEADY_FAIL_ABOVE_MA):
                return reason or f"{role} measured {value} mA, above {STEADY_FAIL_ABOVE_MA} mA"
        return reason

    def packet(self, data):
        payload = (json_value({"synthetic": self.session.mode == "synthetic", **data}) + "\n").encode()
        digest = hashlib.sha256(payload).hexdigest()
        record = next((p for p, item in self.session.files.items()
                       if item["role"] == "U4.record" and item["event"] == "output" and item["sha256"] == digest), None)
        if record is None:
            record = self.session.publish("packet", "U4.record", "record.json", payload)
        pin = {"path": str(record), "sha256": digest}
        packet = next((p for p, item in self.session.files.items()
                       if item["role"] == "U4.packet" and item.get("inputs") == [pin]), None)
        if packet is None:
            packet, _ = self.session.run_packet("packet", "U4.packet", record)
        return packet, record

    def report(self):
        session = self.session
        required = ["U4.setup.checked"]
        missing, data = {}, {}
        for name in CONFIGURATIONS:
            if name == "c":
                required.append("U4.c.choice")
                if self.get("U4.c.choice") is None:
                    break
                if self.get("U4.c.choice") == "not built":
                    data[name] = "not built"
                    break
            data[name] = self.configuration_data(name, missing)
        packet = record = None
        timer = self.timer_result()
        if not missing and data.keys() == CONFIGURATIONS.keys():
            if isinstance(timer, str):
                data["timer"] = timer
            elif timer is not None and session.restore_state == "confirmed":
                data["timer"] = {**timer, "flash_main_restored": True}
            packet, record = self.packet(data)
        required.append("U4.timer.choice")
        if self.get("U4.timer.choice") == "measure" and timer is None:
            missing["U4.timer.result"] = "missing observation"
            if self.get("U4.timer.observation") == "measured":
                for field in ("peak_ma", "duration_s"):
                    if self.get(f"U4.timer.{field}") is None:
                        missing[f"U4.timer.{field}"] = "missing answer"
        if session.restore_state in ("pending", "unknown"):
            missing["U4.timer.flash_main_restored"] = "unconfirmed restore"
        if not self.get("U4.setup.checked"):
            self.gates.add("U4.setup.production")
        report = session.report(answers=required, gates=sorted(self.gates))
        report["missing"].update(missing)
        if record is not None:
            report["record"], report["packet"] = str(record), str(packet)
            code = session.files[packet]["returncode"]
            report["packets"]["U4.packet"] = code
            if not (report["missing"] or session.stopped or session.paused) and code in (0, 1, 3, 4):
                report["state"] = "handoff ready"
        if self.get("U4.stop.reason"):
            report["stop_reason"] = self.get("U4.stop.reason")
        return report


def record_u4(session, *, pause=False, stop=False, restore=None, ask=None, notice=None):
    def console(prompt):
        print(prompt, end="", file=sys.stderr, flush=True)
        return input()

    flow = U4(session, ask or console, notice or (lambda msg: print(msg, file=sys.stderr)))
    try:
        if not session.stopped and (reason := flow.recovered_stop()):
            flow.record_stop("recovery", reason)
        if restore == "confirmed":
            flow.restore()
        elif restore:
            session.restore("restore", restore)
        elif not session.stopped:
            if stop:
                session.stop()
            elif pause:
                session.pause()
            else:
                flow.collect()
    except EndCollection:
        pass
    return flow.report()
