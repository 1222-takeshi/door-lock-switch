"""Synthetic tests for tools/u5_crosscheck.py: one evidence index and one U5
packet metadata file built from tools/samples/, checked together so that an
unperformed, short or contradicted U5 claim is never read as a pass."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
TOOL, SAMPLES = HERE / "u5_crosscheck.py", HERE / "samples"


def rows(name, keep_comments=False):  # no SYNTHETIC comment = the real-label path
    text = (SAMPLES / name).read_text()
    return text if keep_comments else "".join(l for l in text.splitlines(True) if not l.startswith("#"))


A, B, F = rows("u5_initial.csv"), rows("u5_verify_pass.csv"), rows("u5_verify_fail.csv")
META = dict(schema="u5-packet/1", synthetic=False, r_top_ohm=119800, r_bot_ohm=100100,
            meter_model="Bench DMM", supply_model="Bench 0-30 V", wiring_photo="u5.jpg",
            initial_adc_cal=1.00, initial_divider_ratio=2.20, verify_adc_cal=1.0638, verify_divider_ratio=2.20)


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class U5CrosscheckTest(unittest.TestCase):
    def check(self, code, *expected, status="pass", synthetic=False, files=None, arts=None, meta=None):
        files = dict({"a.csv": A, "b.csv": B, "u5.jpg": "jpg"}, **(files or {}))
        arts = arts or [("csv", "a.csv", synthetic), ("csv", "b.csv", synthetic), ("photo", "u5.jpg", synthetic)]
        units = {u: dict(status="not_run", artifacts=[]) for u in ("U2", "U3", "U4", "U6")}
        units["U5"] = dict(status=status, artifacts=[] if status == "not_run" else
                           [dict(kind=k, path=p, synthetic=s) for k, p, s in arts])
        meta = {**META, "synthetic": synthetic, "initial_csv_sha256": sha(files["a.csv"]),
                "verify_csv_sha256": sha(files["b.csv"]), **(meta or {})}
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for name, text in files.items():
                (d / name).write_text(text)
            (d / "index.json").write_text(json.dumps(dict(schema="bench-evidence-index/1", synthetic=synthetic,
                                                          units=units)))
            (d / "meta.json").write_text(json.dumps({k: v for k, v in meta.items() if v is not None}))
            run = subprocess.run([sys.executable, "-I", str(TOOL), str(d / "index.json"), str(d / "meta.json")],
                                 capture_output=True, text=True, timeout=120)
        out = run.stdout + run.stderr
        self.assertEqual(run.returncode, code, out)
        for fragment in expected:
            self.assertIn(fragment, out)
        if code:
            self.assertNotIn("CONSISTENT: index U5 pass", out)
        return out

    def test_pass_agrees(self):
        self.check(0, "index U5: pass", "packet: pass", "Outcome: RESULT: PASS", "CONSISTENT")

    def test_unperformed_is_never_a_pass(self):
        out = self.check(1, "UNPERFORMED", "packet not checked", status="not_run")
        self.assertNotIn("packet:", out)
        self.check(1, "UNPERFORMED", status="incomplete")
        self.check(1, "UNPERFORMED", status="incomplete", files={"b.csv": F})

    def test_recorded_fail_agrees_but_is_not_a_pass(self):
        self.check(3, "packet: fail", "CONSISTENT: U5 fail", status="fail", files={"b.csv": F})
        hot = ("6.60,3.000", "6.60,3.400")
        self.check(3, "STOP: round 1", status="fail", files={"a.csv": A.replace(*hot), "b.csv": B.replace(*hot)})

    def test_claims_contradicted_by_the_packet(self):
        self.check(2, "INCONSISTENT: index claims U5 pass but the packet reads fail", files={"b.csv": F})
        self.check(2, "INCONSISTENT: index claims U5 fail but the packet reads pass", status="fail")
        # Index accepts any two csv files for U5; the packet rejects these.
        junk = {"a.csv": "meter_pack_v,adc_pin_v\n", "b.csv": "meter_pack_v,adc_pin_v,x\n"}
        self.check(2, "packet reads invalid", files=junk)
        self.check(2, "round order", "packet reads invalid", meta=dict(verify_adc_cal=1.07))

    def test_rounds_are_matched_by_hash_not_by_listing_order(self):
        arts = [("csv", "b.csv", False), ("csv", "a.csv", False), ("photo", "u5.jpg", False)]
        self.check(0, "on a.csv, b.csv", arts=arts)
        self.check(2, "round order", meta=dict(initial_csv_sha256=sha(B), verify_csv_sha256=sha(A)))

    def test_missing_or_foreign_csv(self):
        self.check(2, "needs verify_csv_sha256", meta=dict(verify_csv_sha256=None))
        self.check(2, "verify_csv_sha256 is not one of the indexed", meta=dict(verify_csv_sha256=sha(F)))
        # A synthetic-labelled csv in a real index does not count, as in evidence_index.py.
        self.check(2, "verify_csv_sha256 is not one of the indexed", files={"b.csv": F, "c.csv": B},
                   arts=[("csv", "a.csv", False), ("csv", "b.csv", False), ("csv", "c.csv", True),
                         ("photo", "u5.jpg", False)], meta=dict(verify_csv_sha256=sha(B)))
        out = self.check(2, "evidence index rejected", "pass needs at least 2 real csv",
                         arts=[("csv", "a.csv", False), ("photo", "u5.jpg", False)])
        self.assertNotIn("packet:", out)
        real_photo = [("csv", "a.csv", True), ("csv", "b.csv", False), ("photo", "u5.jpg", False)]
        self.check(2, "evidence index rejected", arts=real_photo)

    def test_synthetic_never_passes(self):
        both = {"a.csv": rows("u5_initial.csv", True), "b.csv": rows("u5_verify_pass.csv", True)}
        self.check(4, "SYNTHETIC: format example", synthetic=True, files=both)
        self.check(2, "packet reads invalid", synthetic=True, files=both, meta=dict(verify_adc_cal=1.07))
        self.check(2, "INCONSISTENT: index synthetic=False", meta=dict(synthetic=True))
        self.check(2, "evidence index rejected", synthetic=True, files=both,
                   arts=[("csv", "a.csv", False), ("csv", "b.csv", True), ("photo", "u5.jpg", True)])
        self.check(2, "evidence index rejected", files=both)

    def test_invalid_index_status(self):
        self.check(2, "conditional is not documented", status="conditional")


if __name__ == "__main__":
    unittest.main()
