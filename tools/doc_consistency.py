"""Check explicit GPIO / light / timer claims in the CURRENT docs against the firmware.

  python3 tools/doc_consistency.py [--root DIR]

Firmware (firmware/door_lock.ino, tools/light_servo_bench/light_servo_bench.ino)
is the source of truth; docs are never trusted over it. Dependency-free.
Exit 0: no mismatch. Exit 1: mismatch (file:line reported). Exit 2: setup error
(missing source/doc, constant not parsable, expected claim not found, stale
exclusion). Nothing is edited. Details: firmware/README.md "Doc consistency".

Coverage (explicit phrases only, no prose inference):
  docs: README.md, docs/BENCH_WIRING.md, docs/BENCH_QUICKSTART.md,
        firmware/README.md (pin table and wake table)
  pins: every PIN_* int in the firmware must be registered in PIN_CLAIMS and
        every registered pin must exist in the firmware and be claimed by at
        least one current doc line (else setup error). Claims are the role
        phrases in PIN_CLAIMS plus the pin table rows. Other GPIO<n> mentions are listed
        as "unchecked" and only required to be a real firmware pin.
  consts: LIGHT_SERVO_REST_ANGLE, LIGHT_PRESS_DELTA_DEG, LIGHT_PUSH_HOLD_MS,
        LIGHT_UPPER_PRESS_SIGN, TIMER_WAKEUP_US (hours), bench pressDelta and CYCLE_MS (seconds).
  bench: SERVO_PIN, REST_ANGLE, pressDelta, HOLD_MS, STEP_MS_PER_DEG must
        match their production counterparts in firmware/door_lock.ino.
        An intentional difference declares both the bench and production values.
        CYCLE_MS and TIMER_WAKEUP_US are compared in milliseconds. The checker
        also recognises the bench press guard and the production timer registration,
        and checks that the bench serial key map (a, b, +, -, r) matches its
        documented actions while production accepts no serial input.
  svg:  docs/assets/bench-wiring.svg GPIO labels must be pins that
        BENCH_WIRING.md verifiably uses; label-to-role layout is NOT parsed.
Excluded (see EXCLUDED, each must still match or it is reported stale):
  history lines; the temporary 60 s build (tools/bench.sh override, not a
  firmware constant); docs/LIGHT_SWITCH.md, THUMB_TURN_STUDY.md, PLAN.md,
  ASSEMBLY.md, POWER_BUDGET.md, README.ja.md (design studies / other scope).
"""

import argparse
from fractions import Fraction
from pathlib import Path
import re
import sys

FW, BENCH = "firmware/door_lock.ino", "tools/light_servo_bench/light_servo_bench.ino"
DOCS = ("README.md", "docs/BENCH_WIRING.md", "docs/BENCH_QUICKSTART.md", "firmware/README.md")
SVG = "docs/assets/bench-wiring.svg"
EXCLUDED = (("docs/BENCH_QUICKSTART.md", r"used to say GPIO\d+", "history of a fixed ASSEMBLY.md error"),)

# pin constant -> regexes whose group 1 is the GPIO number (table rows: no GPIO prefix).
PIN_CLAIMS = {
    # PIN_LOCK_SERVO: lock work is on hold; only the firmware/README.md pin table row states it.
    "PIN_LOCK_SERVO": (r"^\| (\d+) \| MG946R の信号線",),
    "PIN_LIGHT_SERVO": (r"servo signal to GPIO(\d+)", r"Connect GPIO(\d+) to servo signal", r"^\| (\d+) \| 9 g servo signal",
                        r"^\| (\d+) \| 9G の信号線"),
    # "...pull-up to 3.3 V; GPIO33 and" ends a wrapped line (next line: "GPIO32 have no button pressed").
    "PIN_LIGHT_BUTTON": (r"GPIO(\d+) button", r"button between GPIO(\d+) and", r"pull-up to 3\.3 V; GPIO(\d+) and$",
                         r"^\| (\d+) \| light button", r"^\| (\d+) \| 照明ボタン", r"照明ボタン（GPIO(\d+)）"),
    "PIN_LOCK_BUTTON": (r"^GPIO(\d+) have no button", r"^\| (\d+) \| lock button", r"^\| (\d+) \| 施錠ボタン", r"施錠ボタン（GPIO(\d+)）"),
    "PIN_DOOR_SENSOR": (r"jumper GPIO(\d+) (?:directly|straight)", r"GPIO(\d+) (?:\(door sensor\)|10 kOhm to GND|to GND \(so|stays tied)",
                        r"kΩ from GPIO(\d+) to GND", r"see GPIO(\d+) below", r"^\| (\d+) \| door sensor",
                        r"^\| (\d+) \| リードスイッチ", r"ドアセンサ（GPIO(\d+)、"),
    "PIN_LOCK_STATE": (r"from GPIO(\d+) to ESP32 3\.3 V", r"GPIO(\d+) 10 kOhm to 3\.3 V", r"GPIO(\d+) keeps its", r"^\| (\d+) \| lock-state", r"^\| (\d+) \| 回し切り検出マイクロスイッチ"),
    "PIN_BATTERY_ADC": (r"\(GPIO(\d+) floats\)", r"GPIO(\d+) is left floating", r"GPIO(\d+) battery divider", r"R_TOP from supply\+ to GPIO(\d+)",
                        r"R_BOT from GPIO(\d+) to GND", r"GPIO(\d+) pin \(to GND\)", r"^\| (\d+) \| battery divider",
                        r"^\| (\d+) \| 電池電圧の分圧出力", r"→ GPIO(\d+) → R_BOT"),
    "PIN_SERVO_POWER_EN": (r"GPIO(\d+) FET", r"^\| (\d+) \| servo-power FET", r"^\| (\d+) \| サーボ電源FETのゲート"),
    "PIN_STATUS_LED": (r"^\| (\d+) \| status LED", r"^\| (\d+) \| 状態表示LED"),
}
# (bench constant, firmware constant, declared (bench, production) pair or None)
BENCH_CONSTS = (
    ("SERVO_PIN", "PIN_LIGHT_SERVO", None),
    ("REST_ANGLE", "LIGHT_SERVO_REST_ANGLE", None),
    ("pressDelta", "LIGHT_PRESS_DELTA_DEG", (11, 12)),  # lower U6 tuning start
    ("HOLD_MS", "LIGHT_PUSH_HOLD_MS", None),
    ("STEP_MS_PER_DEG", "LIGHT_SWEEP_STEP_MS", None),
    ("CYCLE_MS", "TIMER_WAKEUP_MS", (4_000, 21_600_000)),  # auto-press vs deep-sleep timer
)
# Declared bench-only serial key map (production firmware accepts no serial input).
# key -> canonical action: ("press", "A"|"B"), ("delta", signed_step, bound), ("report",)
BENCH_SERIAL_KEYS = {
    "a": ("press", "A"),
    "b": ("press", "B"),
    "+": ("delta", 2, 30),
    "-": ("delta", -2, 4),
    "r": ("report",),
}
QUICKSTART = "docs/BENCH_QUICKSTART.md"
_CHAR_ESCAPES = {"\\n": "\n", "\\r": "\r", "\\t": "\t", "\\'": "'", "\\\\": "\\"}
_SERIAL_PREFIX = r"\bSerial\s*\.\s*"
_SERIAL_INPUT = re.compile(_SERIAL_PREFIX + r"(?:available|read)\b")
_SKETCH_INT = r"(0[0-7]*|[1-9][0-9]*)"
# (label, regex with group 1 = number, firmware value key)
CONST_CLAIMS = (
    ("light rest angle", r"centre \((\d+) deg\)", "LIGHT_SERVO_REST_ANGLE"),
    ("light swing", r"swings about (\d+) deg", "LIGHT_PRESS_DELTA_DEG"),
    ("light swing", r"firmware default (\d+)\)", "LIGHT_PRESS_DELTA_DEG"),
    ("light hold seconds", r"holds about ([\d.]+) s\b", "HOLD_S"),
    ("upper press sign", r"`LIGHT_UPPER_PRESS_SIGN` is ([+-]\d)", "LIGHT_UPPER_PRESS_SIGN"),
    ("timer hours", r"\b(\d+) h timer", "TIMER_H"),
    ("timer hours", r"production \((\d+) h\)", "TIMER_H"),
    ("bench swing", r"bench default is (\d+) deg", "BENCH_DELTA"),
    ("bench cycle seconds", r"presses, alternating A and B, every ([\d.]+) s\b", "BENCH_CYCLE_S"),
)


class Setup(Exception):
    pass


def num(expr):
    """Product of integer literals (with U/L/ULL suffixes) or one signed int; no eval."""
    try:
        out = Fraction(1)
        for part in expr.split("*"):
            out *= int(re.sub(r"[ULul]+$", "", part.strip()).replace("+", ""))
        return out
    except ValueError:
        raise Setup(f"cannot parse constant expression: {expr!r}")


def read(root, rel):
    try:
        return (root / rel).read_text(encoding="utf-8")
    except OSError as e:
        raise Setup(f"{rel}: cannot read ({e.strerror})")


def sketch_code(root, rel):
    return re.sub(r"//[^\n]*|/\*.*?\*/", lambda m: " " + "\n" * m[0].count("\n"),
                  read(root, rel), flags=re.S)


def firmware(root):
    src = sketch_code(root, FW)
    consts = dict(re.findall(r"static const \w+ (\w+)\s*=\s*([^;]+);", src))
    firmware_pins = {n for n in consts if n.startswith("PIN_")}
    unregistered, stale = sorted(firmware_pins - set(PIN_CLAIMS)), sorted(set(PIN_CLAIMS) - firmware_pins)
    if unregistered or stale:
        raise Setup(f"{FW}: PIN_* constants and PIN_CLAIMS differ; no claims registered for: {', '.join(unregistered) or '-'}; "
                    f"registered but not in firmware: {', '.join(stale) or '-'} (update PIN_CLAIMS)")
    vals = {}
    for name in [*PIN_CLAIMS, "LIGHT_SERVO_REST_ANGLE", "LIGHT_PRESS_DELTA_DEG", "LIGHT_PUSH_HOLD_MS", "LIGHT_UPPER_PRESS_SIGN",
                 "LIGHT_SWEEP_STEP_MS", "TIMER_WAKEUP_US"]:
        if name not in consts:
            raise Setup(f"{FW}: constant {name} not found")
        vals[name] = num(consts[name])
    vals["HOLD_S"] = vals["LIGHT_PUSH_HOLD_MS"] / 1000
    vals["TIMER_H"] = vals["TIMER_WAKEUP_US"] / 3_600_000_000
    vals["TIMER_WAKEUP_MS"] = vals["TIMER_WAKEUP_US"] / 1000
    if not re.search(r"\besp_sleep_enable_timer_wakeup\s*\(\s*TIMER_WAKEUP_US\s*\)\s*;", src):
        raise Setup(f"{FW}: expected deep-sleep timer registration with TIMER_WAKEUP_US")
    return vals


def bench_constants(root):
    """Bench sketch constant -> (expression, line number), ignoring comments."""
    src = sketch_code(root, BENCH)
    bench = {}
    for no, line in enumerate(src.splitlines(), 1):
        m = re.search(r"\bstatic\s+(?:const\s+)?(?:unsigned\s+)?\w+\s+(\w+)\s*=\s*([^;]+);", line)
        if m:
            bench[m.group(1)] = (m.group(2).strip(), no)
    for name, _, _ in BENCH_CONSTS:
        if name not in bench:
            raise Setup(f"{BENCH}: {name} not found")
        num(bench[name][0])
    if not re.search(r"\bif\s*\(\s*millis\s*\(\s*\)\s*-\s*last\s*>=\s*CYCLE_MS\s*\)\s*\{"
                     r"\s*last\s*=\s*millis\s*\(\s*\)\s*;\s*press\s*\(\s*nextIsA\s*\)\s*;", src):
        raise Setup(f"{BENCH}: expected automatic press guarded by CYCLE_MS")
    return bench


def _skip_quoted(src, i):
    q = src[i]
    i += 1
    while i < len(src):
        if src[i] == "\\":
            i += 2
            continue
        if src[i] == q:
            return i + 1
        i += 1
    return len(src)


def _scan_delimited(src, start, open_ch, close_ch):
    depth = 0
    i, n = start, len(src)
    while i < n:
        ch = src[i]
        if ch in ("'", '"'):
            i = _skip_quoted(src, i)
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _scan_statement_end(src, start):
    depth = 0
    i, n = start, len(src)
    while i < n:
        ch = src[i]
        if ch in ("'", '"'):
            i = _skip_quoted(src, i)
            continue
        if ch in "({":
            depth += 1
        elif ch in ")}":
            depth -= 1
        elif ch == ";" and depth == 0:
            return i
        i += 1
    return -1


def _split_outside_quotes(text, sep):
    parts, start, i, n, slen = [], 0, 0, len(text), len(sep)
    while i < n:
        if text[i] in ("'", '"'):
            i = _skip_quoted(text, i)
            continue
        if text[i:i + slen] == sep:
            parts.append(text[start:i])
            i += slen
            start = i
            continue
        i += 1
    parts.append(text[start:])
    return parts


def _format_key_action(action):
    kind = action[0]
    if kind == "press":
        return f"press({action[1]})" if len(action) > 1 else "single press"
    if kind == "delta":
        step, bound = action[1], action[2]
        if step > 0:
            return f"pressDelta += {step} (max {bound}) + report"
        return f"pressDelta -= {-step} (min {bound}) + report"
    if kind == "delta_step":
        return f"swing by {action[1]} deg"
    if kind == "report":
        return "report"
    return action[1]


def _quickstart_action(action):
    if action[0] == "press":
        return ("press",)
    if action[0] == "delta":
        return ("delta_step", abs(action[1]))
    return action


def _sketch_int(literal):
    return int(literal, 8 if literal.startswith("0") else 10)


def _classify_sketch_branch(extra, body):
    stmts = [s.strip() for s in _split_outside_quotes(body, ";") if s.strip()]
    if not extra and len(stmts) == 1:
        if re.fullmatch(r"press\s*\(\s*true\s*\)", stmts[0]):
            return ("press", "A")
        if re.fullmatch(r"press\s*\(\s*false\s*\)", stmts[0]):
            return ("press", "B")
        if re.fullmatch(r"report\s*\(\s*\)", stmts[0]):
            return ("report",)
    if len(extra) == 1 and len(stmts) == 2 and re.fullmatch(r"report\s*\(\s*\)", stmts[1]):
        guard, update = extra[0], stmts[0]
        m_lt = (re.fullmatch(rf"pressDelta\s*<\s*{_SKETCH_INT}", guard)
                or re.fullmatch(rf"{_SKETCH_INT}\s*>\s*pressDelta", guard))
        m_inc = (re.fullmatch(rf"pressDelta\s*\+=\s*{_SKETCH_INT}", update)
                 or re.fullmatch(rf"pressDelta\s*=\s*pressDelta\s*\+\s*{_SKETCH_INT}", update))
        if m_lt and m_inc:
            return ("delta", _sketch_int(m_inc.group(1)), _sketch_int(m_lt.group(1)))
        m_gt = (re.fullmatch(rf"pressDelta\s*>\s*{_SKETCH_INT}", guard)
                or re.fullmatch(rf"{_SKETCH_INT}\s*<\s*pressDelta", guard))
        m_dec = (re.fullmatch(rf"pressDelta\s*-=\s*{_SKETCH_INT}", update)
                 or re.fullmatch(rf"pressDelta\s*=\s*pressDelta\s*-\s*{_SKETCH_INT}", update))
        if m_gt and m_dec:
            return ("delta", -_sketch_int(m_dec.group(1)), _sketch_int(m_gt.group(1)))
    desc = "; ".join(stmts)
    if extra:
        desc = f"{' && '.join(extra)}: {desc}"
    return ("other", desc)


def bench_serial_keys(root):
    """Parse the bench sketch's Serial.available() key map handler."""
    src = sketch_code(root, BENCH)
    m = re.search(rf"\bif\s*\(\s*{_SERIAL_PREFIX}available\s*\(\s*\)\s*(?:>\s*0\s*)?\)\s*\{{", src)
    if not m:
        raise Setup(f"{BENCH}: expected Serial.available() command handler")
    handler_line = src.count("\n", 0, m.start()) + 1
    open_brace = m.end() - 1
    close_brace = _scan_delimited(src, open_brace, "{", "}")
    if close_brace < 0:
        raise Setup(f"{BENCH}:{handler_line}: unclosed Serial.available() block")
    parse_errors = []
    for extra_m in _SERIAL_INPUT.finditer(src):
        if not (m.start() <= extra_m.start() <= close_brace):
            no = src.count("\n", 0, extra_m.start()) + 1
            parse_errors.append(f"{BENCH}:{no}: unexpected serial input outside key map handler ({extra_m.group(0)})")
    block_offset = open_brace + 1
    block = src[block_offset:close_brace]
    rm = re.match(rf"\s*(?:char|int)\s+(\w+)\s*=\s*(?:\(\s*char\s*\)\s*)?{_SERIAL_PREFIX}read\s*\(\s*\)\s*;", block)
    if not rm:
        raise Setup(f"{BENCH}:{handler_line}: expected Serial.read() in Serial.available() handler")
    var, pos = rm.group(1), rm.end()
    for extra_m in _SERIAL_INPUT.finditer(block, pos):
        no = src.count("\n", 0, block_offset + extra_m.start()) + 1
        parse_errors.append(f"{BENCH}:{no}: unexpected extra serial input inside key map handler ({extra_m.group(0)})")
    eq_rx = re.compile(
        rf"^(?:{re.escape(var)}\s*==\s*'((?:\\.|[^'\\]))'|'((?:\\.|[^'\\]))'\s*==\s*{re.escape(var)})$"
    )
    keys = {}
    while True:
        pos += re.match(r"\s*", block[pos:]).end()
        if pos >= len(block):
            break
        branch_line = src.count("\n", 0, block_offset + pos) + 1
        bm = re.match(r"(?:else\s+)?if\s*\(", block[pos:])
        if bm:
            open_p = pos + bm.end() - 1
            close_p = _scan_delimited(block, open_p, "(", ")")
            if close_p < 0:
                raise Setup(f"{BENCH}:{branch_line}: unclosed serial key condition")
            cond = block[open_p + 1:close_p].strip()
            pos = close_p + 1
            pos += re.match(r"\s*", block[pos:]).end()
            if pos < len(block) and block[pos] == "{":
                close_b = _scan_delimited(block, pos, "{", "}")
                if close_b < 0:
                    raise Setup(f"{BENCH}:{branch_line}: unclosed serial key body")
                body = block[pos + 1:close_b].strip()
                pos = close_b + 1
            else:
                semi = _scan_statement_end(block, pos)
                if semi < 0:
                    raise Setup(f"{BENCH}:{branch_line}: unterminated serial key statement")
                body = block[pos:semi].strip()
                pos = semi + 1
            key_matches, extra = [], []
            for part in (p.strip() for p in _split_outside_quotes(cond, "&&")):
                em = eq_rx.fullmatch(part)
                if em:
                    raw = em.group(1) or em.group(2)
                    key_matches.append(_CHAR_ESCAPES.get(raw, raw))
                else:
                    extra.append(part)
            if len(key_matches) != 1:
                parse_errors.append(f"{BENCH}:{branch_line}: unrecognised bench serial key condition ({cond})")
                continue
            key = key_matches[0]
            action = _classify_sketch_branch(extra, body)
            if key in keys:
                parse_errors.append(f"{BENCH}:{branch_line}: duplicate bench serial key {key!r}")
            else:
                keys[key] = (action, branch_line)
            continue
        em = re.match(r"else\b", block[pos:])
        if em:
            pos += em.end()
            pos += re.match(r"\s*", block[pos:]).end()
            if pos < len(block) and block[pos] == "{":
                close_b = _scan_delimited(block, pos, "{", "}")
                if close_b < 0:
                    raise Setup(f"{BENCH}:{branch_line}: unclosed serial else body")
                pos = close_b + 1
            else:
                semi = _scan_statement_end(block, pos)
                if semi < 0:
                    raise Setup(f"{BENCH}:{branch_line}: unterminated serial else statement")
                pos = semi + 1
            parse_errors.append(f"{BENCH}:{branch_line}: unexpected fallback else branch in bench serial key map")
            continue
        raise Setup(f"{BENCH}:{branch_line}: cannot parse serial command handler statement")
    return handler_line, keys, parse_errors


def bench_header_serial_keys(root):
    """Parse the bench sketch's '// Serial commands ...:' header comment block."""
    lines = read(root, BENCH).splitlines()
    header_line = None
    for idx, line in enumerate(lines):
        if re.match(r"^//\s*Serial commands\b.*:", line):
            header_line = idx + 1
            break
    if header_line is None:
        raise Setup(f"{BENCH}: expected Serial commands comment block")
    keys, parse_errors = {}, []
    for no in range(header_line + 1, len(lines) + 1):
        cm = re.match(r"^//(.*)$", lines[no - 1])
        if not cm:
            break
        text = cm.group(1).strip()
        if not text:
            break
        for seg in re.split(r"\s{2,}(?='(?:\\.|[^'\\])')", text):
            sm = re.match(r"^('(?:\\.|[^'\\])'(?:\s*/\s*'(?:\\.|[^'\\])')*)\s+(.+)$", seg.strip())
            if not sm:
                parse_errors.append(f"{BENCH}:{no}: malformed header serial command entry {seg!r}")
                continue
            seg_keys = [_CHAR_ESCAPES.get(k.strip()[1:-1], k.strip()[1:-1]) for k in sm.group(1).split("/")]
            desc = re.sub(r"\s+", " ", sm.group(2).strip())
            if len(seg_keys) == 1:
                if desc == "press direction A once":
                    pairs = [(seg_keys[0], ("press", "A"))]
                elif desc == "press direction B once":
                    pairs = [(seg_keys[0], ("press", "B"))]
                elif desc == "report current settings":
                    pairs = [(seg_keys[0], ("report",))]
                else:
                    pairs = [(seg_keys[0], ("other", desc))]
            elif len(seg_keys) == 2:
                dm = re.fullmatch(r"PRESS_DELTA \+- (\d+) deg \(range (\d+)\.\.(\d+)\)", desc)
                if dm:
                    step, lo, hi = int(dm.group(1)), int(dm.group(2)), int(dm.group(3))
                    pairs = [(seg_keys[0], ("delta", step, hi)), (seg_keys[1], ("delta", -step, lo))]
                else:
                    pairs = [(k, ("other", desc)) for k in seg_keys]
            else:
                pairs = [(k, ("other", desc)) for k in seg_keys]
            for key, action in pairs:
                if key in keys:
                    parse_errors.append(f"{BENCH}:{no}: duplicate bench serial key {key!r} in header comment")
                else:
                    keys[key] = (action, no)
    return header_line, keys, parse_errors


def doc_serial_keys(root, rel=QUICKSTART):
    """Parse the documented 'Serial keys: ...' map from docs/BENCH_QUICKSTART.md."""
    text = read(root, rel)
    line_no, keys, parse_errors = None, {}, []
    for no, line in enumerate(text.splitlines(), 1):
        m = re.search(r"Serial keys:\s*(.+?)\.(?:\s|$)", line)
        if not m:
            continue
        line_no = no
        for clause in (c.strip() for c in m.group(1).split(",")):
            cm = re.match(r"^(`[^`]+`(?:/`[^`]+`)*)\s+(.+)$", clause)
            if not cm:
                parse_errors.append(f"{rel}:{no}: malformed bench serial key entry {clause!r}")
                continue
            clause_keys = [k[1:-1] for k in cm.group(1).split("/")]
            desc = re.sub(r"\s+", " ", cm.group(2).strip())
            if desc == "single press":
                action = ("press",)
            elif desc == "report":
                action = ("report",)
            else:
                sm = re.fullmatch(r"swing by (\d+) deg", desc)
                action = ("delta_step", int(sm.group(1))) if sm else ("other", desc)
            for key in clause_keys:
                if key in keys:
                    parse_errors.append(f"{rel}:{no}: duplicate bench serial key {key!r} in documented key map")
                else:
                    keys[key] = (action, no)
    if line_no is None:
        raise Setup(f"{rel}: expected bench serial key map not found")
    m_dir = re.search(r"Direction:\s*press `([^`]+)` once", text)
    if not m_dir:
        raise Setup(f"{rel}: expected U6 direction key claim not found")
    dir_key = m_dir.group(1)
    if BENCH_SERIAL_KEYS.get(dir_key) != ("press", "A"):
        no = text.count("\n", 0, m_dir.start()) + 1
        parse_errors.append(f"{rel}:{no}: U6 direction A key {dir_key!r} does not map to press(A)")
    m_inc = re.search(r"raise in (\d+) deg steps\s+with `([^`]+)`", text)
    if not m_inc:
        raise Setup(f"{rel}: expected U6 swing-raise key claim not found")
    inc_step, inc_key = int(m_inc.group(1)), m_inc.group(2)
    inc_action = BENCH_SERIAL_KEYS.get(inc_key)
    if not (inc_action and inc_action[0] == "delta" and inc_action[1] == inc_step):
        no = text.count("\n", 0, m_inc.start()) + 1
        parse_errors.append(f"{rel}:{no}: U6 swing-raise key {inc_key!r} ({inc_step} deg) "
                            "does not match bench serial key map")
    return line_no, keys, parse_errors


def check_keymap(source, fallback_line, where_desc, got, expected, parse_errors, errors):
    errors.extend(parse_errors)
    for key, want in expected.items():
        if key not in got:
            errors.append(f"{source}:{fallback_line}: bench serial key {key!r} missing from {where_desc} "
                          f"(expected {_format_key_action(want)})")
    for key, (action, no) in got.items():
        if key not in expected:
            errors.append(f"{source}:{no}: unexpected bench serial key {key!r} in {where_desc} "
                          f"({_format_key_action(action)})")
        elif action != expected[key]:
            errors.append(f"{source}:{no}: bench serial key {key!r} in {where_desc} is "
                          f"{_format_key_action(action)}, expected {_format_key_action(expected[key])}")


def check(root):
    vals = firmware(root)
    bench = bench_constants(root)
    vals["BENCH_DELTA"] = num(bench["pressDelta"][0])
    vals["BENCH_CYCLE_S"] = num(bench["CYCLE_MS"][0]) / 1000
    pins = {int(vals[n]): n for n in PIN_CLAIMS}
    errors, notes, found = [], [], set()
    wiring_pins, claimed_pins = set(), set()
    for rel in DOCS:
        excl = [re.compile(p) for f, p, _ in EXCLUDED if f == rel]
        hit = set()
        claims = 0
        for no, line in enumerate(read(root, rel).splitlines(), 1):
            where = f"{rel}:{no}"
            if any(p.search(line) for p in excl):
                hit.update(p.pattern for p in excl if p.search(line))
                continue
            covered = set()
            for pin, regexes in PIN_CLAIMS.items():
                for rx in regexes:
                    for m in re.finditer(rx, line):
                        claims += 1
                        claimed_pins.add(pin)
                        covered.add(m.start(1))
                        if int(m.group(1)) != vals[pin]:
                            errors.append(f"{where}: GPIO{m.group(1)} claimed for {pin}, firmware has {vals[pin]}")
                        elif rel.endswith("WIRING.md"):
                            wiring_pins.add(int(m.group(1)))
            for m in re.finditer(r"GPIO(\d+)", line):
                if m.start(1) in covered:
                    continue
                if int(m.group(1)) not in pins:
                    errors.append(f"{where}: GPIO{m.group(1)} is not a firmware pin")
                else:
                    notes.append(f"{where}: GPIO{m.group(1)} unchecked (no role phrase)")
            for label, rx, key in CONST_CLAIMS:
                for m in re.finditer(rx, line):
                    found.add(rx)
                    if Fraction(m.group(1)) != vals[key]:
                        errors.append(f"{where}: {label} {m.group(1)} claimed, firmware {key}={float(vals[key]):g}")
        for p in [p for f, p, _ in EXCLUDED if f == rel]:
            if p not in hit:
                raise Setup(f"{rel}: exclusion {p!r} matches no line (stale)")
        if rel != DOCS[0] and not claims:
            raise Setup(f"{rel}: no pin claim recognised (update PIN_CLAIMS?)")
    unclaimed = [n for n in PIN_CLAIMS if n not in claimed_pins]
    if unclaimed:
        raise Setup("no current doc line claims: " + ", ".join(unclaimed) + " (update PIN_CLAIMS or the docs)")
    missing = [f"{label}: {rx}" for label, rx, _ in CONST_CLAIMS if rx not in found]
    if missing:
        raise Setup("expected constant claim not found in docs (update CONST_CLAIMS?): " + "; ".join(missing))
    for no, line in enumerate(read(root, SVG).splitlines(), 1):
        for n in re.findall(r">GPIO(\d+)<", line):
            if int(n) not in wiring_pins:
                errors.append(f"{SVG}:{no}: GPIO{n} label is not a pin BENCH_WIRING.md verifiably uses")
    for name, fw_key, declared in BENCH_CONSTS:
        expr, no = bench[name]
        value = num(expr)
        production = vals[fw_key]
        if declared is None:
            if value != production:
                errors.append(f"{BENCH}:{no}: {name}={value} differs from firmware {fw_key}={production}")
            continue
        declared_bench, declared_production = declared
        if production != declared_production:
            errors.append(f"{BENCH}:{no}: firmware {fw_key}={production} differs from declared production value "
                          f"{declared_production} for {name}")
        elif value not in (declared_bench, declared_production):
            errors.append(f"{BENCH}:{no}: {name}={value} differs from firmware {fw_key}={production} "
                          f"and declared intentional bench value {declared_bench}")
    fw_src = sketch_code(root, FW)
    for m in _SERIAL_INPUT.finditer(fw_src):
        no = fw_src.count("\n", 0, m.start()) + 1
        errors.append(f"{FW}:{no}: production firmware must not read serial input ({m.group(0)}); "
                      "serial key map is bench-only")
    handler_line, sketch_keys, sketch_errs = bench_serial_keys(root)
    check_keymap(BENCH, handler_line, "sketch", sketch_keys, BENCH_SERIAL_KEYS, sketch_errs, errors)
    comment_line, comment_keys, comment_errs = bench_header_serial_keys(root)
    check_keymap(BENCH, comment_line, "header comment", comment_keys, BENCH_SERIAL_KEYS, comment_errs, errors)
    qs_line, qs_keys, qs_errs = doc_serial_keys(root, QUICKSTART)
    qs_expected = {k: _quickstart_action(v) for k, v in BENCH_SERIAL_KEYS.items()}
    check_keymap(QUICKSTART, qs_line, "documented key map", qs_keys, qs_expected, qs_errs, errors)
    return errors, notes


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    try:
        errors, notes = check(ap.parse_args(argv).root)
    except Setup as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    for line in notes:
        print(f"note: {line}")
    for line in errors:
        print(f"MISMATCH: {line}")
    print(f"{'FAIL' if errors else 'OK'}: {len(errors)} mismatch(es), {len(notes)} unchecked mention(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
