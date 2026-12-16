"""End to end: a synthetic U2-U6 bundle goes through every packet tool and the
evidence index, and is never reported as a physical pass."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_bench_log import U2, U3
from test_evidence_index import ARTS, FILES, TOOL, U4, U6, artifact
from test_u5_packet import SAMPLES

HERE = Path(__file__).resolve().parent
MARK = "# SYNTHETIC\n"
U5_A = (SAMPLES / "u5_initial.csv").read_text()
U5_B = (SAMPLES / "u5_verify_pass.csv").read_text()
U5_META = dict(schema="u5-packet/1", synthetic=True, r_top_ohm=119800, r_bot_ohm=100100,
               meter_model="Bench DMM", supply_model="Bench 0-30 V", wiring_photo="u5.jpg",
               initial_adc_cal=1.00, initial_divider_ratio=2.20,
               verify_adc_cal=1.0638, verify_divider_ratio=2.20,
               initial_csv_sha256=hashlib.sha256(U5_A.encode()).hexdigest(),
               verify_csv_sha256=hashlib.sha256(U5_B.encode()).hexdigest())


def tool(*args):
    return subprocess.run([sys.executable, "-I", *map(str, args)], capture_output=True,
                          text=True, timeout=30)


class SyntheticBundleE2E(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        files = {k: v for k, v in FILES.items() if k.endswith((".jpg", ".mp4"))}
        files.update({"u2.log": MARK + "\n".join(U2), "u3.log": MARK + "\n".join(U3),
                      "u4.json": json.dumps(dict(U4, synthetic=True)),
                      "u5a.csv": U5_A, "u5b.csv": U5_B,
                      "u6.json": json.dumps(U6), "press.txt": "# SYNTHETIC\nboot"})
        files.update({"meta-u5.json": json.dumps(U5_META),
                      "meta-u2.json": json.dumps(dict(commit="abc1234", board="ESP32", port="/dev/ttyUSB0",
                                                      photo="u2.jpg", production_restore_log="press.txt", synthetic=True)),
                      "meta-u3.json": json.dumps(dict(commit="abc1234", board="ESP32", port="/dev/ttyUSB0",
                                                      u2_record="u2.log", production_restore_log="press.txt",
                                                      stage_b_checklist="stage-b.txt", photo="u3.jpg",
                                                      video="u3.mp4", first_press_direction="clockwise",
                                                      supply="bench", synthetic=True)),
                      "meta-u6.json": json.dumps(dict(synthetic=True, photo="u6.jpg", video="u6.mp4"))})
        for name, text in files.items():
            (self.dir / name).write_text(text, encoding="utf-8")
        self.index = dict(schema="bench-evidence-index/1", synthetic=True,
                          units={u: dict(status="pass", artifacts=[artifact(a, True) for a in specs])
                                 for u, specs in ARTS.items()})

    def write_index(self):
        path = self.dir / "index.json"
        path.write_text(json.dumps(self.index), encoding="utf-8")
        return path

    def test_every_packet_tool_reports_synthetic_not_pass(self):
        d = self.dir
        runs = {"U2": tool(HERE / "u2_packet.py", d / "meta-u2.json", d / "u2.log"),
                "U3": tool(HERE / "u3_packet.py", d / "meta-u3.json", d / "u3.log"),
                "U4": tool(HERE / "u4_packet.py", d / "u4.json"),
                "U5": tool(HERE / "u5_packet.py", d / "meta-u5.json", d / "u5a.csv", d / "u5b.csv"),
                "U6": tool(HERE / "u6_packet.py", d / "meta-u6.json", d / "u6.json")}
        for unit, run in runs.items():
            with self.subTest(unit=unit):
                self.assertEqual(run.returncode, 4, run.stdout + run.stderr)
                self.assertIn("SYNTHETIC", run.stdout.upper())

    def test_index_accepts_bundle_only_as_synthetic_example(self):
        run = tool(TOOL, self.write_index(), "--u5-meta", self.dir / "meta-u5.json")
        out = run.stdout + run.stderr
        self.assertEqual(run.returncode, 4, out)
        for unit in ARTS:
            self.assertIn(f"{unit}: pass", out)
        self.assertIn("CONSISTENT:", out)
        self.assertIn("SYNTHETIC: format example only", out)
        self.assertNotIn("VALID", out)

    def test_relabelling_the_bundle_real_is_refused(self):
        self.index["synthetic"] = False
        for entry in self.index["units"].values():
            for art in entry["artifacts"]:
                art["synthetic"] = False
        U5_META_REAL = dict(U5_META, synthetic=False)
        (self.dir / "meta-u5.json").write_text(json.dumps(U5_META_REAL), encoding="utf-8")
        run = tool(TOOL, self.write_index(), "--u5-meta", self.dir / "meta-u5.json")
        out = run.stdout + run.stderr
        self.assertEqual(run.returncode, 2, out)
        self.assertIn("labelled real", out)
        self.assertNotIn("VALID", out.replace("INVALID", ""))

    def test_mixing_a_real_artifact_into_the_synthetic_index_is_refused(self):
        self.index["units"]["U2"]["artifacts"][1]["synthetic"] = False
        run = tool(TOOL, self.write_index())
        self.assertEqual(run.returncode, 2, run.stdout)
        self.assertIn("real artifact inside a synthetic index", run.stdout)


if __name__ == "__main__":
    unittest.main()
