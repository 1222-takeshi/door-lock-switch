from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parent
FILES = ("README.md", "docs/BENCH_WIRING.md", "docs/BENCH_QUICKSTART.md", "docs/assets/bench-wiring.svg",
         "firmware/README.md", "firmware/door_lock.ino", "tools/light_servo_bench/light_servo_bench.ino")


class DocConsistencyTest(unittest.TestCase):
    def run_copy(self, edits, code, *expected):
        """Copy the sources, apply (file, old, new) edits (new=None deletes the file), run the checker."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in FILES:
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(REPO / rel, root / rel)
            for rel, old, new in edits:
                path = root / rel
                if new is None:
                    path.unlink()
                    continue
                text = path.read_text(encoding="utf-8")
                self.assertIn(old, text, f"test edit target missing in {rel}")
                path.write_text(text.replace(old, new), encoding="utf-8")
            run = subprocess.run([sys.executable, "-I", str(TOOLS / "doc_consistency.py"), "--root", str(root)],
                                 capture_output=True, text=True)
        out = run.stdout + run.stderr
        self.assertEqual(run.returncode, code, out)
        for fragment in expected:
            self.assertIn(fragment, out)

    def test_current_repo_passes(self):
        run = subprocess.run([sys.executable, "-I", str(TOOLS / "doc_consistency.py")], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("OK: 0 mismatch", run.stdout)

    def test_pin_mismatch(self):
        w, q = "docs/BENCH_WIRING.md", "docs/BENCH_QUICKSTART.md"
        self.run_copy([(w, "Connect GPIO14 to servo signal", "Connect GPIO15 to servo signal")], 1,
                      f"{w}:56: GPIO15 claimed for PIN_LIGHT_SERVO, firmware has 14")
        self.run_copy([(q, "| 35 | door sensor", "| 34 | door sensor")], 1, f"{q}:", "PIN_DOOR_SENSOR")
        self.run_copy([(q, "GPIO33 button to", "GPIO32 button to")], 1, "GPIO32 claimed for PIN_LIGHT_BUTTON")
        self.run_copy([(q, "GPIO27 FET", "GPIO26 FET")], 1, "PIN_SERVO_POWER_EN")
        self.run_copy([(q, "GPIO36 10 kOhm", "GPIO99 10 kOhm")], 1, "GPIO99 claimed for PIN_LOCK_STATE, firmware has 36")
        self.run_copy([(q, "so tap, do not hold.", "so tap GPIO99, do not hold.")], 1, "GPIO99 is not a firmware pin")

    def test_lock_servo_claim(self):
        f = "firmware/README.md"
        self.run_copy([(f, "| 13 | MG946R の信号線", "| 12 | MG946R の信号線")], 1, f"{f}:", "GPIO12 claimed for PIN_LOCK_SERVO, firmware has 13")
        self.run_copy([("firmware/door_lock.ino", "PIN_LOCK_SERVO     = 13", "PIN_LOCK_SERVO     = 25")], 1,
                      "claimed for PIN_LOCK_SERVO, firmware has 25")
        # The claim vanishing from the docs is an error, not a silent loss of coverage.
        self.run_copy([(f, "| 13 | MG946R の信号線", "| 13 | MG946R signal")], 2, "no current doc line claims: PIN_LOCK_SERVO")

    def test_pin_registry_matches_firmware(self):
        fw = "firmware/door_lock.ino"
        # A new firmware pin without registered claims, and a registered pin gone from the firmware, both fail setup.
        self.run_copy([(fw, "static const int PIN_STATUS_LED", "static const int PIN_SPARE = 4;\nstatic const int PIN_STATUS_LED")], 2,
                      "no claims registered for: PIN_SPARE")
        self.run_copy([(fw, "static const int PIN_LOCK_SERVO ", "static const int PIN_LOCK_SERVO_X ")], 2,
                      "no claims registered for: PIN_LOCK_SERVO_X", "registered but not in firmware: PIN_LOCK_SERVO")

    def test_light_button_end_of_line_is_specific(self):
        q = "docs/BENCH_QUICKSTART.md"
        # An unrelated line ending in "GPIOn and" must not be taken as a light button claim.
        self.run_copy([(q, "so tap, do not hold.", "so tap, do not hold. Unrelated GPIO34 and\nmore.")], 0, "OK: 0 mismatch", "GPIO34 unchecked")
        # The intended wrapped-line claim is still checked.
        self.run_copy([(q, "3.3 V; GPIO33 and", "3.3 V; GPIO32 and")], 1, "GPIO32 claimed for PIN_LIGHT_BUTTON")

    def test_firmware_is_source_of_truth(self):
        self.run_copy([("firmware/door_lock.ino", "PIN_LIGHT_SERVO    = 14", "PIN_LIGHT_SERVO    = 25")], 1,
                      "claimed for PIN_LIGHT_SERVO, firmware has 25")

    def test_constant_mismatch(self):
        q = "docs/BENCH_QUICKSTART.md"
        self.run_copy([(q, "swings about 12 deg", "swings about 20 deg")], 1, "light swing 20 claimed, firmware LIGHT_PRESS_DELTA_DEG=12")
        self.run_copy([(q, "centre (90 deg)", "centre (80 deg)")], 1, "LIGHT_SERVO_REST_ANGLE=90")
        self.run_copy([(q, "holds about 0.3 s", "holds about 1 s")], 1, "HOLD_S=0.3")
        self.run_copy([(q, "is +1;", "is -1;")], 1, "LIGHT_UPPER_PRESS_SIGN=1")
        self.run_copy([(q, "bench default is 11 deg", "bench default is 9 deg")], 1, "BENCH_DELTA=11")
        self.run_copy([("docs/BENCH_WIRING.md", "production (6 h)", "production (12 h)")], 1, "TIMER_H=6")
        self.run_copy([("firmware/door_lock.ino", "6ULL * 3600ULL", "12ULL * 3600ULL")], 1, "TIMER_H=12")

    def test_bench_sketch_drift(self):
        b = "tools/light_servo_bench/light_servo_bench.ino"
        self.run_copy([(b, "SERVO_PIN = 14", "SERVO_PIN = 25")], 1,
                      f"{b}:26: SERVO_PIN=25 differs from firmware PIN_LIGHT_SERVO=14")
        self.run_copy([(b, "REST_ANGLE = 90", "REST_ANGLE = 80")], 1,
                      f"{b}:27: REST_ANGLE=80 differs from firmware LIGHT_SERVO_REST_ANGLE=90")
        self.run_copy([(b, "HOLD_MS = 300", "HOLD_MS = 400")], 1,
                      "HOLD_MS=400 differs from firmware LIGHT_PUSH_HOLD_MS=300")
        self.run_copy([(b, "STEP_MS_PER_DEG = 12", "STEP_MS_PER_DEG = 10")], 1,
                      "STEP_MS_PER_DEG=10 differs from firmware LIGHT_SWEEP_STEP_MS=12")

    def test_production_sketch_drift_from_bench(self):
        fw = "firmware/door_lock.ino"
        self.run_copy([(fw, "PIN_LIGHT_SERVO    = 14", "PIN_LIGHT_SERVO    = 25")], 1,
                      "SERVO_PIN=14 differs from firmware PIN_LIGHT_SERVO=25")
        self.run_copy([(fw, "LIGHT_SERVO_REST_ANGLE = 90", "LIGHT_SERVO_REST_ANGLE = 80")], 1,
                      "REST_ANGLE=90 differs from firmware LIGHT_SERVO_REST_ANGLE=80")
        self.run_copy([(fw, "LIGHT_PUSH_HOLD_MS = 300", "LIGHT_PUSH_HOLD_MS = 400")], 1,
                      "HOLD_MS=300 differs from firmware LIGHT_PUSH_HOLD_MS=400")
        self.run_copy([(fw, "LIGHT_SWEEP_STEP_MS    = 12", "LIGHT_SWEEP_STEP_MS    = 10")], 1,
                      "STEP_MS_PER_DEG=12 differs from firmware LIGHT_SWEEP_STEP_MS=10")

    def test_missing_bench_constant(self):
        b = "tools/light_servo_bench/light_servo_bench.ino"
        self.run_copy([(b, "SERVO_PIN = 14;", "SIGNAL_PIN = 14;")], 2, f"{b}: SERVO_PIN not found")
        self.run_copy([(b, "HOLD_MS = 300;", "HOLD = 300;")], 2, f"{b}: HOLD_MS not found")
        self.run_copy([(b, "CYCLE_MS = 4000;", "INTERVAL_MS = 4000;")], 2, f"{b}: CYCLE_MS not found")

    def test_bench_declared_difference(self):
        b = "tools/light_servo_bench/light_servo_bench.ino"
        # pressDelta=11 is a declared intentional difference from production 12; either value passes.
        self.run_copy([(b, "pressDelta = 11", "pressDelta = 12"),
                       ("docs/BENCH_QUICKSTART.md", "bench default is 11 deg", "bench default is 12 deg")], 0, "OK: 0 mismatch")
        # Drifting to a third value fails, naming both accepted values.
        self.run_copy([(b, "pressDelta = 11", "pressDelta = 9"),
                       ("docs/BENCH_QUICKSTART.md", "bench default is 11 deg", "bench default is 9 deg")], 1,
                      f"{b}:32: pressDelta=9 differs from firmware LIGHT_PRESS_DELTA_DEG=12 and declared intentional bench value 11")

    def test_bench_declared_difference_checks_production(self):
        fw = "firmware/door_lock.ino"
        q = "docs/BENCH_QUICKSTART.md"
        for delta in (13, 11):
            with self.subTest(production_delta=delta):
                self.run_copy([(fw, "LIGHT_PRESS_DELTA_DEG  = 12", f"LIGHT_PRESS_DELTA_DEG  = {delta}"),
                               (q, "swings about 12 deg", f"swings about {delta} deg"),
                               (q, "firmware default 12)", f"firmware default {delta})")], 1,
                              f"LIGHT_PRESS_DELTA_DEG={delta} differs from declared production value 12 for pressDelta",
                              "FAIL: 1 mismatch(es)")

    def test_bench_cycle_declared_difference(self):
        bench = "tools/light_servo_bench/light_servo_bench.ino"
        quickstart = "docs/BENCH_QUICKSTART.md"
        self.run_copy([(bench, "CYCLE_MS = 4000", "CYCLE_MS = 21600000"),
                       (quickstart, "alternating A and B, every 4 s", "alternating A and B, every 21600 s")],
                      0, "OK: 0 mismatch")
        self.run_copy([(bench, "CYCLE_MS = 4000", "CYCLE_MS = 5000"),
                       (quickstart, "alternating A and B, every 4 s", "alternating A and B, every 5 s")],
                      1, "CYCLE_MS=5000 differs from firmware TIMER_WAKEUP_MS=21600000 "
                      "and declared intentional bench value 4000", "FAIL: 1 mismatch(es)")

    def test_bench_cycle_doc_drift(self):
        self.run_copy([("docs/BENCH_QUICKSTART.md", "alternating A and B, every 4 s", "alternating A and B, every 5 s")],
                      1, "bench cycle seconds 5 claimed, firmware BENCH_CYCLE_S=4")

    def test_bench_cycle_declared_difference_checks_production(self):
        self.run_copy([("firmware/door_lock.ino", "6ULL * 3600ULL", "12ULL * 3600ULL"),
                       ("docs/BENCH_QUICKSTART.md", "6 h timer", "12 h timer"),
                       ("docs/BENCH_WIRING.md", "production (6 h)", "production (12 h)"),
                       ("firmware/README.md", "6 h timer", "12 h timer")],
                      1, "TIMER_WAKEUP_MS=43200000 differs from declared production value 21600000 for CYCLE_MS",
                      "FAIL: 1 mismatch(es)")

    def test_declared_timing_applied_by_sketches(self):
        self.run_copy([("tools/light_servo_bench/light_servo_bench.ino", "millis() - last >= CYCLE_MS",
                        "millis() - last >= 5000")], 2, "expected automatic press guarded by CYCLE_MS")
        self.run_copy([("firmware/door_lock.ino", "esp_sleep_enable_timer_wakeup(TIMER_WAKEUP_US);",
                        "// esp_sleep_enable_timer_wakeup(TIMER_WAKEUP_US);")],
                      2, "expected deep-sleep timer registration with TIMER_WAKEUP_US")

    def test_bench_keymap_sketch_key_added(self):
        b = "tools/light_servo_bench/light_servo_bench.ino"
        self.run_copy([(b, "else if (c == 'r') report();",
                        "else if (c == 'r') report();\n    else if (c == 'p') report();")],
                      1, f"{b}:79: unexpected bench serial key 'p' in sketch (report)", "FAIL: 1 mismatch(es)")
        self.run_copy([(b, "if (c == 'a') press(true);", "if (c == 'a' || c == 'A') press(true);")],
                      1, "unrecognised bench serial key condition", "bench serial key 'a' missing from sketch")
        self.run_copy([(b, "else if (c == 'r') report();",
                        "else if (c == 'r') report();\n    else report();")],
                      1, "unexpected fallback else branch in bench serial key map")
        self.run_copy([(b, "nextIsA = !nextIsA;", "nextIsA = !nextIsA;\n    (void)Serial.read();")],
                      1, "unexpected serial input outside key map handler (Serial.read)")

    def test_bench_keymap_sketch_key_removed(self):
        b = "tools/light_servo_bench/light_servo_bench.ino"
        self.run_copy([(b, "    else if (c == 'r') report();\n", "")],
                      1, f"{b}:72: bench serial key 'r' missing from sketch (expected report)", "FAIL: 1 mismatch(es)")
        self.run_copy([(b, "else if (c == 'b') press(false);", "// else if (c == 'b') press(false);")],
                      1, f"{b}:72: bench serial key 'b' missing from sketch (expected press(B))", "FAIL: 1 mismatch(es)")

    def test_bench_keymap_spaced_serial_access(self):
        b = "tools/light_servo_bench/light_servo_bench.ino"
        self.run_copy([(b, "  static unsigned long last = 0;",
                        "  if (Serial . available()) {\n"
                        "    if (Serial . read() == 'p') report();\n"
                        "  }\n"
                        "  static unsigned long last = 0;")],
                      1, "unexpected serial input outside key map handler (Serial . read)")
        self.run_copy([(b, "Serial.available()", "Serial . available()"),
                       (b, "Serial.read()", "Serial . read()")], 0, "OK: 0 mismatch")

    def test_bench_keymap_octal_threshold(self):
        b = "tools/light_servo_bench/light_servo_bench.ino"
        self.run_copy([(b, "pressDelta < 30", "pressDelta < 030")],
                      1, "bench serial key '+' in sketch is pressDelta += 2 (max 24) + report")
        self.run_copy([(b, "pressDelta < 30", "pressDelta < 036")], 0, "OK: 0 mismatch")

    def test_bench_keymap_sketch_key_remapped(self):
        b = "tools/light_servo_bench/light_servo_bench.ino"
        self.run_copy([(b, "if (c == 'a') press(true);\n    else if (c == 'b') press(false);",
                        "if (c == 'a') press(false);\n    else if (c == 'b') press(true);")],
                      1, f"{b}:74: bench serial key 'a' in sketch is press(B), expected press(A)",
                      f"{b}:75: bench serial key 'b' in sketch is press(A), expected press(B)")
        self.run_copy([(b, "else if (c == 'r') report();", "else if (c == 's') report();")],
                      1, "bench serial key 'r' missing from sketch", "unexpected bench serial key 's' in sketch")
        self.run_copy([(b, "else if (c == 'r') report();", "else if (c == 'r') press(true);")],
                      1, f"{b}:78: bench serial key 'r' in sketch is press(A), expected report")
        self.run_copy([(b, "pressDelta += 2", "pressDelta += 3")],
                      1, f"{b}:76: bench serial key '+' in sketch is pressDelta += 3 (max 30) + report, "
                      "expected pressDelta += 2 (max 30) + report")
        self.run_copy([(b, "pressDelta < 30", "pressDelta < 25")],
                      1, f"{b}:76: bench serial key '+' in sketch is pressDelta += 2 (max 25) + report, "
                      "expected pressDelta += 2 (max 30) + report")
        self.run_copy([(b, "pressDelta > 4", "pressDelta > 6")],
                      1, f"{b}:77: bench serial key '-' in sketch is pressDelta -= 2 (min 6) + report, "
                      "expected pressDelta -= 2 (min 4) + report")
        self.run_copy([(b, "{ pressDelta += 2; report(); }", "{ pressDelta -= 2; report(); }")],
                      1, f"{b}:76: bench serial key '+' in sketch is pressDelta < 30: pressDelta -= 2; report()")
        self.run_copy([(b, "{ pressDelta += 2; report(); }", "{ pressDelta += 2; }")],
                      1, f"{b}:76: bench serial key '+' in sketch is pressDelta < 30: pressDelta += 2")
        self.run_copy([(b, "else if (c == 'b') press(false);", "else if (c == 'a') press(false);")],
                      1, "duplicate bench serial key 'a'", "bench serial key 'b' missing from sketch")

    def test_bench_keymap_quickstart_doc_drift(self):
        q = "docs/BENCH_QUICKSTART.md"
        self.run_copy([(q, "`r` report.", "`r` report, `p` pause.")],
                      1, f"{q}:453: unexpected bench serial key 'p' in documented key map (pause)",
                      "FAIL: 1 mismatch(es)")
        self.run_copy([(q, ", `r` report.", ".")],
                      1, f"{q}:453: bench serial key 'r' missing from documented key map (expected report)",
                      "FAIL: 1 mismatch(es)")
        self.run_copy([(q, "`a`/`b` single press", "`a` single press")],
                      1, f"{q}:453: bench serial key 'b' missing from documented key map (expected single press)",
                      "FAIL: 1 mismatch(es)")
        self.run_copy([(q, "`a`/`b` single press, `+`/`-` swing by 2 deg, `r` report.",
                        "`a`/`b` report, `+`/`-` swing by 2 deg, `r` single press.")],
                      1, "bench serial key 'a' in documented key map is report, expected single press",
                      "bench serial key 'r' in documented key map is single press, expected report")
        self.run_copy([(q, "`r` report.", "`s` report.")],
                      1, "bench serial key 'r' missing from documented key map",
                      "unexpected bench serial key 's' in documented key map")
        self.run_copy([(q, "swing by 2 deg", "swing by 3 deg")],
                      1, "bench serial key '+' in documented key map is swing by 3 deg, expected swing by 2 deg",
                      "bench serial key '-' in documented key map is swing by 3 deg, expected swing by 2 deg")
        self.run_copy([(q, "Direction: press `a` once.", "Direction: press `b` once.")],
                      1, "U6 direction A key 'b' does not map to press(A)")
        self.run_copy([(q, "with `+` if a press falls short", "with `-` if a press falls short")],
                      1, "U6 swing-raise key '-' (2 deg) does not match bench serial key map")

    def test_bench_keymap_header_comment_drift(self):
        b = "tools/light_servo_bench/light_servo_bench.ino"
        self.run_copy([(b, "//   'r' report current settings",
                        "//   'r' report current settings\n//   'p' pause auto-cycle")],
                      1, f"{b}:19: unexpected bench serial key 'p' in header comment (pause auto-cycle)",
                      "FAIL: 1 mismatch(es)")
        self.run_copy([(b, "//   'r' report current settings\n", "")],
                      1, f"{b}:15: bench serial key 'r' missing from header comment (expected report)",
                      "FAIL: 1 mismatch(es)")
        self.run_copy([(b, "'a' press direction A once    'b' press direction B once",
                        "'a' press direction B once    'b' press direction A once")],
                      1, f"{b}:16: bench serial key 'a' in header comment is press(B), expected press(A)",
                      f"{b}:16: bench serial key 'b' in header comment is press(A), expected press(B)")
        self.run_copy([(b, "'+' / '-'  PRESS_DELTA +- 2 deg (range 4..30)",
                        "'-' / '+'  PRESS_DELTA +- 2 deg (range 4..30)")],
                      1, f"{b}:17: bench serial key '+' in header comment is pressDelta -= 2 (min 4) + report",
                      f"{b}:17: bench serial key '-' in header comment is pressDelta += 2 (max 30) + report")
        self.run_copy([(b, "PRESS_DELTA +- 2 deg (range 4..30)", "PRESS_DELTA +- 3 deg (range 4..30)")],
                      1, f"{b}:17: bench serial key '+' in header comment is pressDelta += 3 (max 30) + report")
        self.run_copy([(b, "(range 4..30)", "(range 6..30)")],
                      1, f"{b}:17: bench serial key '-' in header comment is pressDelta -= 2 (min 6) + report")

    def test_bench_keymap_missing_structure_and_production_guard(self):
        b = "tools/light_servo_bench/light_servo_bench.ino"
        q = "docs/BENCH_QUICKSTART.md"
        fw = "firmware/door_lock.ino"
        self.run_copy([(b, "if (Serial.available())", "if (false)")],
                      2, f"{b}: expected Serial.available() command handler")
        self.run_copy([(b, "// Serial commands (115200):", "// Commands:")],
                      2, f"{b}: expected Serial commands comment block")
        self.run_copy([(q, "Serial keys: `a`/`b` single press, `+`/`-` swing by 2 deg, `r` report.",
                        "No serial keys listed.")],
                      2, f"{q}: expected bench serial key map not found")
        self.run_copy([(fw, "Serial.begin(115200);", "Serial.begin(115200);\n  if (Serial.available()) (void)Serial.read();")],
                      1, f"{fw}:", "production firmware must not read serial input")

    def test_bench_keymap_declared_table_enforced(self):
        b = "tools/light_servo_bench/light_servo_bench.ino"
        q = "docs/BENCH_QUICKSTART.md"
        # Adding a key across sketch, header comment, and quickstart still fails until declared.
        self.run_copy([(b, "//   'r' report current settings",
                        "//   'r' report current settings\n//   'p' pause auto-cycle"),
                       (b, "else if (c == 'r') report();",
                        "else if (c == 'r') report();\n    else if (c == 'p') report();"),
                       (q, "`r` report.", "`r` report, `p` pause.")],
                      1, "unexpected bench serial key 'p' in sketch",
                      "unexpected bench serial key 'p' in header comment",
                      "unexpected bench serial key 'p' in documented key map",
                      "FAIL: 3 mismatch(es)")

    def test_svg_label(self):
        self.run_copy([("docs/assets/bench-wiring.svg", ">GPIO36<", ">GPIO32<")], 1, "bench-wiring.svg:", "GPIO32 label")

    def test_missing_source_or_doc(self):
        self.run_copy([("firmware/door_lock.ino", "", None)], 2, "firmware/door_lock.ino: cannot read")
        self.run_copy([("docs/BENCH_QUICKSTART.md", "", None)], 2, "BENCH_QUICKSTART.md: cannot read")
        self.run_copy([("docs/assets/bench-wiring.svg", "", None)], 2, "bench-wiring.svg: cannot read")
        self.run_copy([("firmware/door_lock.ino", "LIGHT_PUSH_HOLD_MS", "LIGHT_HOLD")], 2, "LIGHT_PUSH_HOLD_MS not found")
        self.run_copy([("firmware/door_lock.ino", "6ULL * 3600ULL", "six * 3600ULL")], 2, "cannot parse")

    def test_lost_claims_are_errors(self):
        self.run_copy([("docs/BENCH_QUICKSTART.md", "swings about 12 deg", "swings about twelve deg")], 2, "expected constant claim not found")

    def test_history_exclusion(self):
        q = "docs/BENCH_QUICKSTART.md"
        # A wrong GPIO on the explicitly excluded history line is ignored ...
        self.run_copy([(q, "used to say GPIO33 is tapped", "used to say GPIO32 button is tapped")], 0, "OK:")
        # ... but the same text on a current line is caught, and a vanished history line is a stale exclusion.
        self.run_copy([(q, "used to say GPIO33 is tapped", "now says GPIO32 button is tapped")], 2, "stale")


if __name__ == "__main__":
    unittest.main()
