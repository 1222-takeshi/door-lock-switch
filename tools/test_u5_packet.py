import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
TOOL, SAMPLES = HERE / "u5_packet.py", HERE / "samples"
META = dict(schema="u5-packet/1", synthetic=False, r_top_ohm=119800, r_bot_ohm=100100,
            meter_model="Bench DMM", supply_model="Bench 0-30 V", wiring_photo="u5-wiring.jpg",
            initial_adc_cal=1.00, initial_divider_ratio=2.20, verify_adc_cal=1.0638, verify_divider_ratio=2.20)


def rows(name, keep_comments=False):  # dropping the SYNTHETIC comment exercises the real-label path
    text = (SAMPLES / name).read_text()
    return text if keep_comments else "".join(l for l in text.splitlines(True) if not l.startswith("#"))


A, B = rows("u5_initial.csv"), rows("u5_verify_pass.csv")
HOT = ("6.60,3.000", "6.60,3.400")


class U5InputSafetyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "meta").write_text(json.dumps(META))
        (self.root / "initial").write_text(A)
        (self.root / "verify").write_text(rows("u5_verify_fail.csv"))

    def packet(self, *args, script=TOOL, driver=(), stdin=""):
        return subprocess.run([sys.executable, "-I", *driver, script, *args], cwd=self.root,
                              input=stdin, text=True, capture_output=True, timeout=5)

    def test_firmware_reference_must_also_be_a_file(self):
        (self.root / "tools").mkdir()
        for script in (TOOL, HERE / "bench.sh"):
            shutil.copy(script, self.root / "tools")
        (self.root / "firmware").mkdir()
        (self.root / "firmware/door_lock.ino").symlink_to(os.devnull)
        (self.root / "verify").write_text(B)
        run = self.packet("meta", "initial", "verify", script="tools/u5_packet.py")
        self.assertEqual(run.returncode, 2, run.stdout)

    def test_special_files_are_never_opened(self):
        os.mkfifo(self.root / "ttyUSB0")
        (self.root / "link").symlink_to("ttyUSB0")
        for i in range(3):
            with self.subTest(position=i):
                args = ["meta", "initial", "verify"]
                args[i] = "link"  # opening the FIFO would block
                run = self.packet(*args)
                self.assertEqual(run.returncode, 2, run.stdout)
                self.assertIn("saved file", run.stdout)

    def test_calculator_uses_the_hashed_csv_not_inherited_stdin(self):
        for name in ("verify=0", "-"):
            with self.subTest(name=name):
                shutil.copy(self.root / "verify", self.root / name)
                run = self.packet("meta", "initial", name, stdin="# SYNTHETIC\n" + B)
                self.assertEqual(run.returncode, 3, run.stdout)
                self.assertIn("Outcome: RESULT: FAIL", run.stdout)

    def test_replacing_csv_after_hashing_cannot_turn_fail_into_pass(self):
        driver = """
import runpy, sys
from pathlib import Path
def replace_on_calc(event, args):
    if event == 'subprocess.Popen':
        Path('verify').write_bytes(Path('replacement').read_bytes())
sys.addaudithook(replace_on_calc)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""
        (self.root / "replacement").write_text("# SYNTHETIC\n" + B)
        run = self.packet("meta", "initial", "verify", driver=("-c", driver))
        self.assertEqual((self.root / "verify").read_text(), "# SYNTHETIC\n" + B)
        self.assertEqual(run.returncode, 3, run.stdout)
        self.assertIn("Outcome: RESULT: FAIL", run.stdout)


class U5PacketTest(unittest.TestCase):
    def check(self, code, *expected, meta=None, a=A, b=B, raw=None, missing=False):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "a.csv").write_text(a)
            (d / "b.csv").write_text(b)
            (d / "m.json").write_text(raw if raw is not None else json.dumps(dict(META, **(meta or {}))))
            names = ("m.json", "none.csv" if missing else "a.csv", "b.csv")
            run = subprocess.run([sys.executable, "-I", str(TOOL), *(str(d / n) for n in names)],
                                 capture_output=True, text=True, timeout=60)
        out = run.stdout + run.stderr
        self.assertEqual(run.returncode, code, out)
        for fragment in expected:
            self.assertIn(fragment, out)
        if code:
            self.assertNotIn("Outcome: RESULT: PASS", out)
            self.assertNotIn("+static const float", out)
        return out

    def test_real_pass_proposes_diff_only(self):
        out = self.check(0, "Outcome: RESULT: PASS", "-static const float ADC_CAL       = 1.00f;",
                         "+static const float ADC_CAL       = 1.0638f;", "firmware is not edited")
        self.assertNotIn("DIVIDER_RATIO = 2.20f", out)
        for text in (A, B):
            self.assertIn(hashlib.sha256(text.encode()).hexdigest(), out)
        self.assertIn("ADC_CAL       = 1.00f;", (HERE.parent / "firmware" / "door_lock.ino").read_text())
        self.check(0, "+static const float DIVIDER_RATIO = 2.1968f;", "ADC_CAL       = 1.0654f;",
                   meta=dict(verify_adc_cal=1.0654, verify_divider_ratio=2.1968))

    def test_fail_and_unsafe_pin(self):
        self.check(3, "RESULT: FAIL", b=rows("u5_verify_fail.csv"))
        self.check(3, "STOP: round 1 pin voltage above 3.3 V", a=A.replace(*HOT), b=B.replace(*HOT))
        self.check(3, "RESULT: FAIL", b=B.replace(*HOT))

    def test_synthetic_never_passes(self):
        both = dict(a=rows("u5_initial.csv", True), b=rows("u5_verify_pass.csv", True))
        self.check(4, "SYNTHETIC format example", meta=dict(synthetic=True), **both)
        self.check(4, "no physical result", meta=dict(synthetic=True))
        self.check(2, "content says SYNTHETIC", **both)

    def test_metadata(self):
        for field in META:
            with self.subTest(missing=field):
                self.check(2, f"MISSING: {field}", raw=json.dumps({k: v for k, v in META.items() if k != field}))
        for change, msg in ((dict(r_top_ohm=0), "INVALID: r_top_ohm"), (dict(r_bot_ohm=True), "INVALID: r_bot_ohm"),
                            (dict(meter_model=" "), "INVALID: meter_model"), (dict(synthetic="no"), "INVALID: synthetic"),
                            (dict(verify_adc_cal=9), "INVALID: verify_adc_cal"), (dict(extra=1), "UNKNOWN: extra"),
                            (dict(schema="u5-packet/0"), "INVALID: schema")):
            with self.subTest(change=change):
                self.check(2, msg, meta=change)
        self.check(2, "duplicate field synthetic", raw='{"synthetic": false, "synthetic": true}')
        self.check(2, "INVALID: metadata must be a JSON object", raw="[]")
        self.check(2, "INVALID", raw="{")
        self.check(2, "INVALID", missing=True)

    def test_round_order_and_calculator_failure(self):
        self.check(2, "round order", a=B, b=A)
        self.check(2, "same file contents", b=A)
        self.check(2, "round order", meta=dict(verify_adc_cal=1.07))
        self.check(2, "round order", meta=dict(verify_divider_ratio=2.3))
        self.check(2, "round 2 calculator failed (exit 1)", b="".join(B.splitlines(True)[:6]))
        self.check(2, "round 1 calculator failed (exit 1)", a=A.replace("4.50,", "4.90,", 1))

    def test_hashes(self):
        pinned = dict(initial_csv_sha256=hashlib.sha256(A.encode()).hexdigest(),
                      verify_csv_sha256=hashlib.sha256(B.encode()).hexdigest().upper())
        self.check(0, "Outcome: RESULT: PASS", meta=pinned)
        self.check(2, "sha256 mismatch: initial CSV", meta=dict(initial_csv_sha256="0" * 64))
        self.check(2, "INVALID: verify_csv_sha256", meta=dict(verify_csv_sha256="abc"))
        out = self.check(0, "u5-calc exit 0, output sha256 ")
        self.assertRegex(out, r"Round 2 \(verify\): u5-calc exit 0, output sha256 [0-9a-f]{64}")


if __name__ == "__main__":
    unittest.main()
