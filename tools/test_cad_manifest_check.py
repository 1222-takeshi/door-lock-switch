from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parent
FILES = ["cad/light_switch/PRINTING.md", "cad/light_switch/README.md", "tools/cad_expected.json", "tools/check_cad.sh",
         *(f"cad/light_switch/{n}.scad" for n in ("wall_bracket", "arm_two_spoke", "dummy_rocker"))]


class CadManifestTest(unittest.TestCase):
    def run_copy(self, edits, code, *expected):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in FILES:
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(REPO / rel, root / rel)
            for rel, old, new in edits:
                p = root / rel
                text = p.read_text(encoding="utf-8")
                self.assertIn(old, text)
                p.write_text(text.replace(old, new, 1), encoding="utf-8")
            run = subprocess.run([sys.executable, "-I", str(TOOLS / "cad_manifest_check.py"), "--root", str(root)],
                                 capture_output=True, text=True)
        out = run.stdout + run.stderr
        self.assertEqual(run.returncode, code, out)
        for fragment in expected:
            self.assertIn(fragment, out)

    def test_current_repo(self):
        run = subprocess.run([sys.executable, "-I", str(TOOLS / "cad_manifest_check.py")], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_synthetic_mismatches(self):
        P = "cad/light_switch/PRINTING.md"
        self.run_copy([(P, "| 75 x 60 x 80", "| 76 x 60 x 80")], 1, "A1: manifest size")
        self.run_copy([(P, "75 x 80, 60 tall", "75 x 60, 80 tall")], 1, "A1: footprint")
        self.run_copy([("tools/check_cad.sh", "dummy_rocker.scad -D 'part=\"paddle\"'", "dummy_rocker.scad -D 'part=\"box\"'")],
                      1, "A4: check_cad.sh")
        self.run_copy([(P, "(`paddle`)", "(`flap`)")], 1, "A4: part=flap")
        self.run_copy([(P, "| Layer height | 0.2 mm", "| Layer height | 0.3 mm")], 1, "layer height", "top/bottom")
        self.run_copy([(P, "| A2 | Two-spoke", "| A9 | Two-spoke")], 2, "A2: table row")


if __name__ == "__main__":
    unittest.main()
