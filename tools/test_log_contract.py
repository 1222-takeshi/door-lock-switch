"""Pin the production firmware log contract the Stage A session depends on.

The expected strings are written out literally here (not imported from the log
analyzers), compared with firmware/door_lock.ino, and the lines the firmware
would print are fed to bench_log.py and restore_log.py. A firmware change to
these lines fails here before it can break a real session observation.
"""

import importlib.util
import re
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
SKETCH = TOOLS.parent / "firmware/door_lock.ino"

BOOT = ("[boot] 電池 ", "%")
SLEEP = "[sleep] deep sleep へ移行します"
TIMER = ("[timer] 電池 ", "% / ")
LEVELS = ("十分", "低下", "要交換")
LOCK_OPEN = "[lock] ドアが開いているため施錠しません"


def load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def function_body(source, signature):
    start = source.index(signature)
    open_brace = source.index("{", start)
    depth = 0
    for i in range(open_brace, len(source)):
        depth += {"{": 1, "}": -1}.get(source[i], 0)
        if depth == 0:
            return source[open_brace:i + 1]
    raise AssertionError(f"unterminated {signature}")


def dbg_calls(body):
    """Ordered (macro, argument) pairs of DBG/DBGLN calls in a code block."""
    return re.findall(r"\b(DBGLN|DBG)\(([^;]*)\);", body)


class LogContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = SKETCH.read_text(encoding="utf-8")
        cls.setup = function_body(cls.src, "void setup()")

    def test_debug_serial_enabled_at_115200(self):
        self.assertRegex(self.src, r"#define DEBUG_SERIAL 1\b")
        self.assertIn("Serial.begin(115200)", self.setup)
        self.assertRegex(self.src, r"#define DBG\(\.\.\.\)\s+Serial\.print\(__VA_ARGS__\)")
        self.assertRegex(self.src, r"#define DBGLN\(\.\.\.\) Serial\.println\(__VA_ARGS__\)")

    def test_sleep_line_is_last_output_before_deep_sleep(self):
        body = function_body(self.src, "static void enterDeepSleep()")
        calls = dbg_calls(body)
        self.assertEqual(calls, [("DBGLN", f'"{SLEEP}"')])
        self.assertLess(body.index(SLEEP), body.index("Serial.flush()"))
        self.assertLess(body.index("Serial.flush()"), body.index("esp_deep_sleep_start()"))
        # setup() must end by sleeping, so [sleep] closes every wake.
        self.assertRegex(self.setup.rstrip(), r"enterDeepSleep\(\);\s*\}$")

    def test_boot_branch_lines(self):
        branch = self.setup[self.setup.index("// 初回起動"):]
        branch = branch[:branch.index("enterDeepSleep();\n}")]
        self.assertEqual(dbg_calls(branch), [
            ("DBG", f'"{BOOT[0]}"'), ("DBG", "pct, 0"), ("DBGLN", f'"{BOOT[1]}"')])
        # The boot branch is the fall-through: not timer, not ext1.
        self.assertRegex(self.setup, r"\}\s*else\s*\{\s*// 初回起動")

    def test_boot_branch_prints_nothing_else(self):
        branch = self.setup[self.setup.index("// 初回起動"):]
        branch = branch[:branch.index("enterDeepSleep();\n}")]
        self.assertNotIn("[lock]", branch)
        self.assertNotIn("runLockSequence", branch)
        self.assertNotIn("Serial.", branch)

    def test_timer_branch_lines_and_order(self):
        start = self.setup.index("if (cause == ESP_SLEEP_WAKEUP_TIMER)")
        branch = self.setup[start:self.setup.index("else if (cause == ESP_SLEEP_WAKEUP_EXT1)")]
        self.assertEqual(dbg_calls(branch), [
            ("DBG", f'"{TIMER[0]}"'), ("DBG", "pct, 0"), ("DBG", f'"{TIMER[1]}"'),
            ("DBGLN", "batteryLevelName(lv)")])
        self.assertLess(branch.index("batteryLevelName(lv)"), branch.index("notifyBatteryIfNeeded"))
        self.assertLess(branch.index("notifyBatteryIfNeeded"), branch.index("runLockSequence()"))

    def test_battery_level_names(self):
        body = function_body(self.src, "static const char* batteryLevelName")
        self.assertEqual(re.findall(r'return "([^"]*)"', body), list(LEVELS))

    def test_door_open_lock_line_is_first_in_lock_sequence(self):
        body = function_body(self.src, "static bool runLockSequence()")
        head = body[:body.index("}") + 1]
        self.assertRegex(head, r"if \(!isDoorClosed\(\)\)")
        self.assertEqual(dbg_calls(head), [("DBGLN", f'"{LOCK_OPEN}"')])
        self.assertIn("return false", head)

    def test_notify_stub_line_unchanged(self):
        # Skipped by bench_log.py/restore_log.py by exact text; the stub must stay that line.
        self.assertIn('DBGLN("[notify] 通知は未設定のためスキップ（スタブ）")', self.src)

    def test_analyzers_accept_the_firmware_session(self):
        bench, restore = load("bench_log"), load("restore_log")
        self.assertEqual(bench.LOCK_SKIP, LOCK_OPEN)
        self.assertEqual(restore.bench_log.LOCK_SKIP, LOCK_OPEN)
        messages = bench.MESSAGES
        self.assertEqual(messages[SLEEP], "sleep")
        self.assertEqual(messages[LOCK_OPEN], "lock skip")
        boot = f"{BOOT[0]}87{BOOT[1]}"
        timers = [f"{TIMER[0]}87{TIMER[1]}{level}" for level in LEVELS]
        # Every level string the firmware can print must parse as a timer wake.
        pattern = re.compile(r"\[timer\] 電池 [0-9]+% / (十分|低下|要交換)")
        for line in timers:
            self.assertRegex(line, pattern)
        self.assertEqual(restore.analyze([boot, SLEEP]), 0)
        lines = [boot, SLEEP] + [timers[0], LOCK_OPEN, SLEEP] * 2
        self.assertEqual(bench.analyze("u2", lines), 0)


if __name__ == "__main__":
    unittest.main()
