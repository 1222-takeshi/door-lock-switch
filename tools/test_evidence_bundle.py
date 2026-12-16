"""Exercise the read-only bundle check with generated files."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_evidence_index import FILES, TOOL, make


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class EvidenceBundleTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.files = dict(FILES)
        self.index = make()
        self.u5 = self.index["units"]["U5"]
        self.meta = dict(schema="u5-packet/1", synthetic=False,
                         initial_csv_sha256=sha(FILES["u5a.csv"]).upper(),
                         verify_csv_sha256=sha(FILES["u5b.csv"]), wiring_photo="u5.jpg")

    def check(self, code, *fragments, raw_meta=None):
        inputs = {**self.files, "index.json": json.dumps(self.index),
                  "meta.json": json.dumps(self.meta) if raw_meta is None else raw_meta}
        for name, contents in inputs.items():
            path = self.base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(contents, encoding="utf-8")

        def snapshot():
            return {p.relative_to(self.base): (p.read_bytes(), p.stat().st_mtime_ns)
                    for p in self.base.rglob("*") if p.is_file()}

        before = snapshot()
        run = subprocess.run([sys.executable, "-I", str(TOOL), str(self.base / "index.json"),
                              "--u5-meta", str(self.base / "meta.json")],
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(snapshot(), before)
        out = run.stdout + run.stderr
        self.assertEqual(run.returncode, code, out)
        for fragment in fragments:
            self.assertIn(fragment, out)
        if code == 2:
            self.assertNotIn("CONSISTENT:", out)
        return out

    def test_references_agree_with_actual_files_and_preserve_status(self):
        self.u5["artifacts"].reverse()
        self.u5["artifacts"][0]["path"] = "photos/wiring.jpg"
        self.files["photos/wiring.jpg"] = self.files.pop("u5.jpg")
        self.meta["wiring_photo"] = "./photos/wiring.jpg"
        self.index["units"]["U4"] = dict(status="not_run", artifacts=[])
        self.check(1, "CONSISTENT:", "U4: not_run", "U5: pass")
        self.u5["status"] = "fail"
        self.index["units"]["U4"] = make()["units"]["U4"]
        self.check(0, "CONSISTENT:", "U5: fail")

    def test_existing_file_and_index_hash_checks_run_first(self):
        art = self.u5["artifacts"][0]
        art["sha256"] = sha(self.files["u5a.csv"])
        self.check(0, "CONSISTENT:")
        self.files["u5a.csv"] += "changed"
        self.check(2, "sha256 mismatch")
        del art["sha256"]
        self.check(2, "initial_csv_sha256 must match")
        art["path"] = "missing.csv"
        self.check(2, "file not found")

    def test_csv_hashes_must_be_present_unique_and_distinct(self):
        verify = self.meta.pop("verify_csv_sha256")
        self.check(2, "verify_csv_sha256 must match")
        self.meta["verify_csv_sha256"] = self.meta["initial_csv_sha256"]
        self.check(2, "distinct CSVs")
        self.meta["verify_csv_sha256"] = verify
        self.files["copy.csv"] = self.files["u5b.csv"]
        self.u5["artifacts"].append(dict(kind="csv", path="copy.csv", synthetic=False))
        self.check(2, "verify_csv_sha256 must match exactly one")

    def test_photo_must_be_indexed_under_u5_with_right_kind(self):
        for path in ("u4.jpg", "u5.mp4", "u5a.csv", "../u5.jpg", str(self.base / "u5.jpg")):
            with self.subTest(path=path):
                self.meta["wiring_photo"] = path
                self.check(2, "wiring_photo must match")

    def test_synthetic_bundle_stays_synthetic(self):
        self.index = make(True)
        self.meta["synthetic"] = True
        out = self.check(4, "CONSISTENT:", "no physical result is established")
        self.assertNotIn("VALID:", out)
        self.meta["synthetic"] = False
        self.check(2, "synthetic flag must match")

    def test_real_packet_cannot_reference_synthetic_extras(self):
        self.files.update({"demo.csv": "SYNTHETIC", "demo.jpg": "SYNTHETIC"})
        self.u5["artifacts"].extend([dict(kind="csv", path="demo.csv", synthetic=True),
                                     dict(kind="photo", path="demo.jpg", synthetic=True)])
        self.meta.update(initial_csv_sha256=sha(self.files["demo.csv"]), wiring_photo="demo.jpg")
        self.check(2, "initial_csv_sha256 must match", "wiring_photo must match")

    def test_incomplete_status_does_not_hide_bad_references(self):
        self.u5["status"] = "incomplete"
        self.u5["artifacts"].pop(1)
        self.check(2, "verify_csv_sha256 must match")

    def test_invalid_packet_metadata(self):
        self.check(2, "u5-packet/1 object", raw_meta="[]")
        self.check(2, "duplicate field synthetic", raw_meta='{"synthetic": true, "synthetic": false}')


if __name__ == "__main__":
    unittest.main()
