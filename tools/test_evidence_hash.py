"""Synthetic tests of tools/evidence_hash.py (made-up files, no hardware)."""

import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_evidence_index import FILES, make

TOOL = Path(__file__).with_name("evidence_hash.py")
INDEX_TOOL = Path(__file__).with_name("evidence_index.py")


def sha(name):
    return hashlib.sha256(FILES[name].encode()).hexdigest()


def strip(index):
    out = copy.deepcopy(index)
    for entry in out["units"].values():
        for art in entry["artifacts"]:
            art.pop("sha256", None)
    return out


class EvidenceHashTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        for name, text in FILES.items():
            (self.base / name).write_text(text, encoding="utf-8")

    def run_tool(self, index, out="out.json", raw=None, argv=None):
        (self.base / "index.json").write_text(raw or json.dumps(index), encoding="utf-8")
        before = {p.name: p.read_bytes() for p in self.base.iterdir() if p.is_file()}
        run = subprocess.run([sys.executable, str(TOOL), str(self.base / "index.json"),
                              *(argv if argv is not None else ["--out", str(self.base / out)])],
                             capture_output=True, text=True)
        for name, data in before.items():  # no input or evidence file is ever modified
            self.assertEqual((self.base / name).read_bytes(), data, name)
        return run.returncode, run.stdout + run.stderr

    def refused(self, index, *fragments, **kw):
        code, out = self.run_tool(index, **kw)
        self.assertEqual(code, 2, out)
        self.assertIn("no output written", out)
        for fragment in fragments:
            self.assertIn(fragment, out)
        return out

    def test_fills_missing_only_and_keeps_everything_else(self):
        index = make()
        arts = index["units"]["U2"]["artifacts"]
        arts[0]["sha256"] = sha("u2.log").upper()  # existing pin, kept byte for byte
        arts[1]["recorded_at"] = "2026-01-05T10:00:00Z"
        code, out = self.run_tool(index)
        self.assertEqual(code, 0, out)
        new = json.loads((self.base / "out.json").read_text(encoding="utf-8"))
        self.assertEqual(new["units"]["U2"]["artifacts"][0]["sha256"], sha("u2.log").upper())
        self.assertEqual(strip(new), strip(index))  # statuses, paths, kinds, labels, times
        count = 0
        for unit, entry in new["units"].items():
            self.assertEqual(entry["status"], index["units"][unit]["status"])
            for art in entry["artifacts"]:
                count += 1
                self.assertEqual(art["sha256"].lower(), hashlib.sha256((self.base / art["path"]).read_bytes()).hexdigest())
        self.assertIn(f"added {count - 1} sha256", out)
        # Key order: sha256 follows path.
        self.assertEqual(list(new["units"]["U3"]["artifacts"][0]), ["kind", "path", "sha256", "synthetic"])
        # The result is accepted by the unchanged validator, with the same verdict as the input.
        run = subprocess.run([sys.executable, str(INDEX_TOOL), str(self.base / "out.json")],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout)

    def test_not_run_and_incomplete_units_are_copied(self):
        index = make()
        index["units"]["U6"] = dict(status="not_run", artifacts=[])
        index["units"]["U5"]["status"] = "incomplete"
        code, out = self.run_tool(index)
        self.assertEqual(code, 0, out)
        new = json.loads((self.base / "out.json").read_text(encoding="utf-8"))
        self.assertEqual(new["units"]["U6"], dict(status="not_run", artifacts=[]))
        self.assertEqual(new["units"]["U5"]["status"], "incomplete")
        self.assertEqual(strip(new), strip(index))

    def test_synthetic_index_stays_synthetic(self):
        index = make(synthetic=True)
        code, out = self.run_tool(index)
        self.assertEqual(code, 0, out)
        new = json.loads((self.base / "out.json").read_text(encoding="utf-8"))
        self.assertIs(new["synthetic"], True)
        self.assertEqual(strip(new), index)
        run = subprocess.run([sys.executable, str(INDEX_TOOL), str(self.base / "out.json")],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 4, run.stdout)

    def test_already_fully_pinned_is_copied_unchanged(self):
        index = make()
        for entry in index["units"].values():
            for art in entry["artifacts"]:
                art["sha256"] = hashlib.sha256((self.base / art["path"]).read_bytes()).hexdigest()
        code, out = self.run_tool(index)
        self.assertEqual(code, 0, out)
        self.assertIn("added 0 sha256", out)
        self.assertEqual(json.loads((self.base / "out.json").read_text(encoding="utf-8")), index)

    def test_wrong_existing_hash_is_refused(self):
        index = make()
        index["units"]["U4"]["artifacts"][1]["sha256"] = "0" * 64
        self.refused(index, "sha256 mismatch")
        self.assertFalse((self.base / "out.json").exists())

    def test_non_string_or_null_existing_hash_is_refused(self):
        for bad in (None, 5, ""):
            with self.subTest(bad=bad):
                index = make()
                index["units"]["U2"]["artifacts"][0]["sha256"] = bad
                self.refused(index)
                self.assertFalse((self.base / "out.json").exists())

    def test_invalid_index_is_refused_without_output(self):
        index = make()
        index["units"]["U2"]["artifacts"][0]["path"] = "missing.log"
        self.refused(index, "file not found")
        index = make()
        index["units"]["U2"]["status"] = "fail"  # analyzer reads the log as pass
        self.refused(index, "analyzer reads")
        self.refused(None, raw="{not json")
        self.refused(None, raw='{"schema": "bench-evidence-index/1", "schema": "x"}', )
        self.assertFalse((self.base / "out.json").exists())

    def test_existing_output_is_never_overwritten(self):
        (self.base / "out.json").write_text("keep me", encoding="utf-8")
        out = self.refused(make(), "already exists")
        self.assertEqual((self.base / "out.json").read_text(encoding="utf-8"), "keep me")
        self.assertIn("out.json", out)

    @unittest.skipUnless(os.name == "posix", "requires a file size limit")
    def test_failed_flush_leaves_no_partial_index(self):
        def limit_output():
            import resource
            resource.setrlimit(resource.RLIMIT_FSIZE, (64, 64))

        index = make(synthetic=True)
        for entry in index["units"].values():
            entry.update(status="not_run", artifacts=[])
        source, out = self.base / "index.json", self.base / "out.json"
        source.write_text(json.dumps(index), encoding="utf-8")
        run = subprocess.run([sys.executable, "-B", str(TOOL), source, "--out", out],
                             capture_output=True, preexec_fn=limit_output)
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertFalse(out.exists())
        self.assertEqual(json.loads(source.read_text(encoding="utf-8")), index)

    def test_output_cannot_be_the_input_or_a_symlink(self):
        self.refused(make(), "already exists", out="index.json")
        self.assertEqual(json.loads((self.base / "index.json").read_text(encoding="utf-8")), make())
        (self.base / "outside.txt").write_text("secret")
        (self.base / "link.json").symlink_to("outside.txt")
        self.refused(make(), "already exists", out="link.json")
        (self.base / "dangling.json").symlink_to("nowhere.json")
        self.refused(make(), "already exists", out="dangling.json")
        self.assertFalse((self.base / "nowhere.json").exists())
        self.assertEqual((self.base / "outside.txt").read_text(), "secret")

    def test_output_must_sit_next_to_the_index(self):
        (self.base / "sub").mkdir()
        self.refused(make(), "same directory", out="sub/out.json")
        self.assertFalse((self.base / "sub" / "out.json").exists())

    def test_out_is_required(self):
        code, out = self.run_tool(make(), argv=[])
        self.assertEqual(code, 2, out)
        self.assertIn("--out", out)


if __name__ == "__main__":
    unittest.main()
