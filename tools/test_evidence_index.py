import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_bench_log import U2, U3

TOOL = Path(__file__).with_name("evidence_index.py")
ROW = dict(wiring="Board alone", photo="a.jpg", supply_path="VIN via diode", supply_v=5,
           meter="Bench DMM", meter_range="20 mA", steady_ma=0.2, readings_ma=[0.2] * 5)
U4 = dict(a=ROW, b=dict(ROW, wiring="Divider restored"), c="not built")
U6 = dict(direction_a="upper", upper_press_sign=1, swing_deg=[13, 13], trials=20, toggles_ok=20,
          double_toggles=0, manual_ok=True, pad_drag=False, clearance_mm=[0.8, 0.7], force_n=[3.2, 3],
          supply="separate 5 V", reset_seen=False, boot_log_captured=True, boot_log="press.txt")
FILES = {"u2.log": "\n".join(U2), "u3.log": "\n".join(U3), "u4.json": json.dumps(U4),
         "u5a.csv": "meter_pack_v,adc_pin_v\n", "u5b.csv": "meter_pack_v,adc_pin_v,x\n",
         "u6.json": json.dumps(U6), "press.txt": "boot",
         **{f"u{n}.{e}": f"{e}{n}" for n in range(2, 7) for e in ("jpg", "mp4")}}
ARTS = {"U2": ["log:u2.log", "photo:u2.jpg"], "U3": ["log:u3.log", "photo:u3.jpg", "video:u3.mp4"],
        "U4": ["record:u4.json", "photo:u4.jpg"], "U5": ["csv:u5a.csv", "csv:u5b.csv", "photo:u5.jpg"],
        "U6": ["record:u6.json", "photo:u6.jpg", "video:u6.mp4", "log:press.txt"]}


def artifact(spec, synthetic):
    kind, path = spec.split(":")
    return dict(kind=kind, path=path, synthetic=synthetic)


def make(synthetic=False):
    units = {u: dict(status="pass", artifacts=[artifact(a, synthetic) for a in specs])
             for u, specs in ARTS.items()}
    return dict(schema="bench-evidence-index/1", synthetic=synthetic, units=units)


class EvidenceIndexTest(unittest.TestCase):
    def run_index(self, index, extra=None, raw=None):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp, "base")
            base.mkdir()
            for name, text in FILES.items():
                base.joinpath(name).write_text(text, encoding="utf-8")
            Path(tmp, "outside.txt").write_text("secret")
            for name, text in (extra or {}).items():
                base.joinpath(name).write_text(text, encoding="utf-8")
            (base / "link.txt").symlink_to("../outside.txt")
            (base / "index.json").write_text(raw or json.dumps(index), encoding="utf-8")
            run = subprocess.run([sys.executable, str(TOOL), str(base / "index.json")],
                                 capture_output=True, text=True)
            return run.returncode, run.stdout + run.stderr

    def check(self, index, code, *fragments, **kw):
        got, out = self.run_index(index, **kw)
        self.assertEqual(got, code, out)
        for fragment in fragments:
            self.assertIn(fragment, out)
        return out

    def mutate(self, change):
        index = make()
        change(index["units"])
        return index

    def test_valid_real_index(self):
        out = self.check(make(), 0, "VALID: every unit", "U4: pass")
        self.assertNotIn("SYNTHETIC", out)

    def test_unperformed_is_valid_but_distinct(self):
        index = self.mutate(lambda u: u.update(U4=dict(status="not_run", artifacts=[])))
        self.check(index, 1, "VALID, UNPERFORMED: U4")
        index = self.mutate(lambda u: u["U6"].update(status="incomplete", artifacts=[]))
        self.check(index, 1, "U6")
        for status, kinds in (("fail", 3), ("conditional", 1)):  # recorded outcomes are not "unperformed"
            record = dict(U4, b=dict(ROW, steady_ma=1.5 if status == "fail" else 0.5))
            index = self.mutate(lambda u: u["U4"].update(status=status))
            self.check(index, 0, f"U4: {status}", extra={"u4.json": json.dumps(record)})

    def test_complete_synthetic_is_recognised(self):
        out = self.check(make(True), 4, "SYNTHETIC: format example only")
        self.assertNotIn("VALID", out)
        index = make(True)
        index["units"]["U2"]["status"] = "fail"
        self.check(index, 2, "claims fail")  # still must agree with the analyzer

    def test_synthetic_labelling(self):
        index = make(True)
        index["units"]["U5"]["artifacts"][0]["synthetic"] = False
        self.check(index, 2, "real artifact inside a synthetic index")
        index = self.mutate(lambda u: u["U2"]["artifacts"][0].update(synthetic=True))
        self.check(index, 2, "U2: pass needs at least 1 real log file(s) indexed")
        self.check(make(), 2, "labelled real", extra={"u2.log": "# SYNTHETIC\n" + FILES["u2.log"]})

    def test_artifact_files(self):
        index = self.mutate(lambda u: u["U3"]["artifacts"][1].update(path="missing.jpg"))
        self.check(index, 2, "file not found")
        index = self.mutate(lambda u: u["U3"]["artifacts"][1].update(sha256="0" * 64))
        self.check(index, 2, "sha256 mismatch")
        good = hashlib.sha256(FILES["u3.jpg"].encode()).hexdigest()
        index = self.mutate(lambda u: u["U3"]["artifacts"][1].update(sha256=good))
        self.check(index, 0)
        for bad in ("../outside.txt", "/etc/passwd", "link.txt", "sub/../../outside.txt", "..\\x"):
            with self.subTest(path=bad):
                index = self.mutate(lambda u: u["U3"]["artifacts"][1].update(path=bad))
                self.check(index, 2, "INVALID")
        index = self.mutate(lambda u: u["U4"]["artifacts"].append(artifact("photo:u2.jpg", False)))
        self.check(index, 2, "already used")

    def test_structure(self):
        self.check(None, 2, "duplicate field U2", raw='{"schema":"x","units":{"U2":{},"U2":{}}}')
        self.check(self.mutate(lambda u: u.update(U7=u["U2"])), 2, "unknown unit 'U7'")
        self.check(self.mutate(lambda u: u.pop("U5")), 2, "U5: missing explicit status")
        self.check(self.mutate(lambda u: u["U2"].update(status="passed")), 2, "unknown status 'passed'")
        self.check(self.mutate(lambda u: u["U2"].update(status="not_run")), 2, "not_run must not list")

    def test_recorded_at_format_and_order(self):
        def stamp(unit, value, i=0):
            return lambda u: u[unit]["artifacts"][i].update(recorded_at=value)
        self.check(self.mutate(stamp("U2", "2026-01-05T10:00:00Z")), 0)
        for bad in ("yesterday", "2026-01-05T10:00:00", 5, None, ""):
            with self.subTest(bad=bad):
                self.check(self.mutate(stamp("U2", bad)), 2, "recorded_at must be")

        def both(u2, u3):
            def f(u):
                u["U2"]["artifacts"][0].update(recorded_at=u2)
                u["U3"]["artifacts"][0].update(recorded_at=u3)
            return self.mutate(f)
        self.check(both("2026-01-05T10:00:00Z", "2026-01-05T10:00:00+00:00"), 0)
        self.check(both("2026-01-05T10:00:00Z", "2026-01-05T09:59:59Z"), 2,
                   "U3: has evidence recorded before the earliest U2 evidence")
        # offsets are compared as instants: 09:00-02:00 is 11:00Z, after U2
        self.check(both("2026-01-05T10:00:00Z", "2026-01-05T09:00:00-02:00"), 0)
        # one-sided timestamps are not an order claim
        self.check(self.mutate(stamp("U3", "2020-01-01T00:00:00Z")), 0)

    def test_non_object_artifacts_are_invalid(self):
        for bad in ("u2.jpg", 5, None, ["photo", "u2.jpg"], True, 1.5):
            with self.subTest(bad=bad):
                index = self.mutate(lambda u: u["U2"]["artifacts"].append(bad))
                self.check(index, 2, "INVALID", "U2 artifact")
        # also when the required files are present and in not_run/incomplete units
        index = self.mutate(lambda u: u.update(U4=dict(status="incomplete", artifacts=["x"])))
        self.check(index, 2, "needs kind, path, synthetic")
        index = self.mutate(lambda u: u["U2"]["artifacts"].insert(0, None))
        self.check(index, 2, "needs kind, path, synthetic")

    def test_pass_needs_minimum_indexed_files(self):
        for unit, drop in (("U2", 0), ("U2", 1), ("U3", 2), ("U5", 1), ("U6", 3)):
            with self.subTest(unit=unit, drop=drop):
                index = self.mutate(lambda u: u[unit]["artifacts"].pop(drop))
                self.check(index, 2, f"{unit}: pass needs")
        self.check(self.mutate(lambda u: u["U4"].update(artifacts=[])), 2, "U4: pass needs")

    def test_prerequisite_graph(self):
        index = self.mutate(lambda u: u.update(U2=dict(status="not_run", artifacts=[])))
        self.check(index, 2, "U3: documented prerequisite U2 is not pass")
        # U4/U5/U6 have no documented order: any owner-chosen subset is fine.
        index = self.mutate(lambda u: [u.update({k: dict(status="not_run", artifacts=[])}) for k in ("U4", "U5")])
        self.check(index, 1, "U6: pass")

    def test_conditional_only_where_documented(self):
        for unit in ("U2", "U3", "U5", "U6"):
            with self.subTest(unit=unit):
                index = self.mutate(lambda u: u[unit].update(status="conditional"))
                self.check(index, 2, f"{unit}: conditional is not documented")

    def test_status_must_match_analyzer(self):
        index = self.mutate(lambda u: u["U4"].update(status="conditional"))
        self.check(index, 2, "claims conditional but analyzer reads record as pass")
        index = self.mutate(lambda u: u["U2"].update(status="incomplete"))
        self.check(index, 2, "claims incomplete but analyzer reads log as pass")

    def test_photo_video_extension_mixup(self):
        # Demonstrated ambiguity: kind alone counted toward pass whatever the file was named.
        index = self.mutate(lambda u: u["U3"]["artifacts"][1].update(path="u3.mp4"))
        self.check(index, 2, "kind photo but the file extension .mp4")
        index = self.mutate(lambda u: u["U3"]["artifacts"][2].update(path="u3.JPG"))
        self.check(index, 2, "kind video but the file extension .JPG")
        # Unlisted extensions are accepted; content is never inspected.
        index = self.mutate(lambda u: u["U2"]["artifacts"][1].update(path="u2.dat"))
        self.check(index, 0, extra={"u2.dat": "x"})

    def test_duplicate_media_bytes_different_paths(self):
        # Demonstrated ambiguity: one capture copied under two names satisfied two slots.
        index = self.mutate(lambda u: u["U3"]["artifacts"][1].update(path="copy.jpg"))
        self.check(index, 2, "same bytes as", extra={"copy.jpg": "jpg2"})
        # Empty media files and identical non-media (template) files are exempt.
        index = self.mutate(lambda u: u["U3"]["artifacts"][1].update(path="e1.jpg"))
        index["units"]["U3"]["artifacts"][2]["path"] = "e2.mp4"
        self.check(index, 0, extra={"e1.jpg": "", "e2.mp4": ""})
        index = self.mutate(lambda u: u["U5"]["artifacts"][1].update(path="same.csv"))
        self.check(index, 0, extra={"same.csv": FILES["u5a.csv"]})


if __name__ == "__main__":
    unittest.main()
