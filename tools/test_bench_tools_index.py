"""Read-only coverage checks for the bench tools index."""

from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "docs/BENCH_TOOLS.md"

# Preflight, checklists, saved records and packets, and evidence checks.
EXPECTED_COMMANDS = {
    "tools/preflight.py",
    "tools/stage_a_checklist.py",
    "tools/stage_b_checklist.py",
    "tools/bench_log.py",
    "tools/u2_packet.py",
    "tools/u3_packet.py",
    "tools/u4_current.py",
    "tools/u4_packet.py",
    "tools/bench.sh u5-calc",
    "tools/u5_packet.py",
    "tools/u6_record.py",
    "tools/u6_packet.py",
    "tools/evidence_index.py",
    "tools/u5_crosscheck.py",
}


class BenchToolsIndexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = INDEX.read_text(encoding="utf-8")

    def test_required_commands_are_named(self):
        commands = set(re.findall(
            r"`(?:python3 )?(tools/[\w./-]+(?: u5-calc)?)(?=[ \t`])",
            self.index,
        ))
        missing = EXPECTED_COMMANDS - commands
        self.assertFalse(missing, f"docs/BENCH_TOOLS.md is missing: {', '.join(sorted(missing))}")

    def test_local_doc_links_exist(self):
        # Check file targets of inline Markdown links, including links with fragments.
        targets = re.findall(r"\]\((?:<([^>\n]+)>|([^\s)]+))", self.index)
        local_links = set()
        for angled, bare in targets:
            target = urlsplit(angled or bare)
            if not target.scheme and not target.netloc and target.path:
                local_links.add(unquote(target.path))

        self.assertTrue(local_links, "docs/BENCH_TOOLS.md has no local file links")
        for link in sorted(local_links):
            with self.subTest(link=link):
                path = ROOT / link[1:] if link.startswith("/") else INDEX.parent / link
                self.assertTrue(path.is_file(), f"docs/BENCH_TOOLS.md links to missing file: {link}")


if __name__ == "__main__":
    unittest.main()
