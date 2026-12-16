"""Exercise the shared recorder using synthetic files in temporary directories."""

from contextlib import redirect_stdout
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import session_recorder as recorder
from test_u4_packet import RECORD as U4_RECORD


TOOLS = Path(__file__).resolve().parent


class RecorderTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.checkout = self.base / "checkout"
        self.checkout.mkdir()
        self.git("init", "-q")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                 "commit", "--allow-empty", "-qm", "fixture")
        self.directory = self.base / "run"

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.checkout), *args], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def session(self, *, resume=False, mode="synthetic", unit="U4", path=None):
        return recorder.open_session(path or self.directory, unit=unit, mode=mode,
                                     resume=resume, checkout=self.checkout)

    def test_typed_history_missing_and_fresh_gates(self):
        with self.session() as session:
            self.assertIsNone(session.answer("b", "U4.b.low", "decimal", "  "))
            self.assertEqual(session.answer("b", "U4.b.current", "decimal", "0.00"), Decimal("0"))
            self.assertEqual(session.answer("b", "U4.b.count", "integer", "0"), 0)
            self.assertEqual(session.answer("b", "U4.b.led", "choice", "no", choices=("yes", "no")), "no")
            for kind, value in (("decimal", "NaN"), ("decimal", "1_000"), ("decimal", "-Infinity"),
                                ("integer", "1.0"), ("choice", "maybe")):
                with self.subTest(kind=kind, value=value), self.assertRaises(ValueError):
                    session.answer("b", "U4.b.low", kind, value, choices=("yes", "no"))
            session.gate("b", "U4.b.wiring", True)
            session.restore("b", "pending")
            session.prompt("b", "U4.b.low", "decimal", "Low (mA)", ask=lambda _: "/pause")
            self.assertTrue(session.report()["paused"])
            with self.assertRaisesRegex(ValueError, "paused"):
                session.answer("b", "U4.b.low", "decimal", "1.5")
        with self.session(resume=True) as session:
            report = session.report(answers=("U4.b.low", "U4.b.current", "U4.b.count", "U4.b.led"),
                                    attachments=("U4.b.photo",), gates=("U4.b.wiring",))
            self.assertEqual(report["missing"], {"U4.b.low": "missing answer", "U4.b.photo": "missing attachment",
                                                 "U4.b.wiring": "unconfirmed gate"})
            self.assertEqual(report["restore"], "pending")
            self.assertEqual(session.answers["U4.b.current"].as_tuple(), Decimal("0.00").as_tuple())
        records = [json.loads(line) for line in (self.directory / "journal.jsonl").read_bytes().splitlines()]
        self.assertTrue(all(record["time"].endswith("+00:00") for record in records))
        self.assertEqual(records[0]["schema"], "u4-u6-session/1")

    def test_stop_remains_terminal_and_restore_stays_visible(self):
        with self.session() as session:
            session.restore("setup", "unknown")
            session.prompt("setup", "U4.setup.note", "text", "Note", ask=lambda _: "/stop")
        with self.session(resume=True) as session:
            self.assertEqual(session.report()["state"], "stopped")
            self.assertEqual(session.report()["restore"], "unknown")
            with self.assertRaisesRegex(ValueError, "STOP"):
                session.gate("setup", "U4.setup.gate", True)
            session.restore("restore", "confirmed")
        with self.session(resume=True) as session:
            self.assertEqual(session.report()["restore"], "confirmed")
            self.assertEqual(session.report()["state"], "stopped")

    def test_directory_binding_and_lock(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            with self.session(path=self.checkout / "run"):
                pass
        with self.assertRaisesRegex(ValueError, "unambiguous"), self.session(path=f"/{self.checkout}/run"):
            pass
        with self.session():
            with self.assertRaises(BlockingIOError), self.session(resume=True):
                pass
        with self.assertRaises(FileExistsError), self.session():
            pass
        for args, message in (({"mode": "real"}, "mode"), ({"unit": "U6"}, "unit")):
            with self.assertRaisesRegex(recorder.Halt, message), self.session(resume=True, **args):
                pass
        alias = self.base / "alias"
        alias.symlink_to(self.base, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"), self.session(path=alias / "new"):
            pass
        other = self.base / "other"
        self.checkout.rename(other)
        saved_checkout = self.checkout
        self.checkout = other
        with self.assertRaisesRegex(recorder.Halt, "checkout"), self.session(resume=True):
            pass
        other.rename(saved_checkout)
        self.checkout = saved_checkout
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                 "commit", "--allow-empty", "-qm", "next")
        with self.assertRaisesRegex(recorder.Halt, "commit"), self.session(resume=True):
            pass

    def test_attachment_copies_and_interrupted_publication(self):
        fixture = self.base / "test photo.jpg"
        fixture.write_bytes(b"example photo")
        with self.session() as session:
            first = session.attach("b", "U4.b.photo", fixture)
            second = session.attach("b", "U4.b.photo", fixture)
            self.assertNotEqual(first, second)
            self.assertEqual(first.parent, Path("."))
            self.assertEqual(session.files[first]["sha256"], hashlib.sha256(fixture.read_bytes()).hexdigest())
            with patch.object(session.journal, "append", side_effect=OSError("interrupted")):
                with self.assertRaisesRegex(OSError, "interrupted"):
                    session.publish("b", "U4.b.derivative", "record.json", b"orphan")
        journal = self.directory / "journal.jsonl"
        journal.write_bytes(journal.read_bytes() + b'{"unflushed":')
        fixture.unlink()
        output = io.StringIO()
        with redirect_stdout(output), self.session(resume=True) as session:
            self.assertEqual((self.directory / first).read_bytes(), b"example photo")
            self.assertEqual(session.report(attachments=("U4.b.photo",))["missing"], {})
            (orphan,) = session.report()["unpublished"]
            self.assertEqual((self.directory / orphan).read_bytes(), b"orphan")
            third = session.publish("b", "U4.b.derivative", "record.json", b"rebuild")
            self.assertNotEqual(str(third), orphan)
        self.assertIn("Ignoring torn final journal record", output.getvalue())
        lines = journal.read_bytes().splitlines(keepends=True)
        journal.write_bytes(b"".join(lines)[:-1])
        with redirect_stdout(output), self.session(resume=True) as session:
            self.assertNotIn(third, session.files)
            self.assertCountEqual(session.report()["unpublished"], (orphan, str(third)))

    def test_empty_missing_and_symlinked_intake(self):
        source = self.base / "photo.jpg"
        empty = self.base / "empty.jpg"
        empty.touch()
        link = self.base / "link.jpg"
        link.symlink_to(empty)
        with self.session() as session:
            for path, error in ((source, "U4.b.photo"), (empty, "empty"), (link, "symlink")):
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, error):
                    session.attach("b", "U4.b.photo", path)
            self.assertEqual(session.report(attachments=("U4.b.photo",))["missing"],
                             {"U4.b.photo": "missing attachment"})
            source.write_bytes(b"SYNTHETIC fixture")
            example = session.attach("b", "U4.b.photo", source)
        with self.session(mode="real", path=self.base / "real-mode-check") as session:
            for path in (source, self.directory / example):
                with self.assertRaisesRegex(ValueError, "synthetic"):
                    session.attach("b", "U4.b.photo", path)
            with self.assertRaisesRegex(ValueError, "synthetic flag"):
                session.publish_json("b", "U4.record", "record.json", {"synthetic": True})

    def test_resume_refuses_corrupt_journal_and_lost_changed_or_symlinked_files(self):
        with self.session() as session:
            path = self.directory / session.publish("b", "U4.b.report", "saved.txt", b"example")
        journal = self.directory / "journal.jsonl"
        original = journal.read_bytes()
        journal.write_bytes(original.replace(b"U4.b.report", b"U4.b.edited"))
        with self.assertRaisesRegex(recorder.Halt, "checksum"), self.session(resume=True):
            pass
        journal.write_bytes(original)
        path.unlink()
        tail = b'{"unflushed":'
        journal.write_bytes(original + tail)
        with self.assertRaisesRegex(recorder.Halt, "U4.b.report"), self.session(resume=True):
            pass
        self.assertEqual(journal.read_bytes(), original + tail)
        journal.write_bytes(original)
        path.write_bytes(b"different")
        with self.assertRaisesRegex(recorder.Halt, "SHA-256"), self.session(resume=True):
            pass
        foreign = self.base / "foreign"
        foreign.write_bytes(b"example")
        path.unlink()
        path.symlink_to(foreign)
        with self.assertRaisesRegex(recorder.Halt, "symlink"), self.session(resume=True):
            pass
        moved_journal = self.base / "journal.jsonl"
        journal.rename(moved_journal)
        journal.symlink_to(moved_journal)
        with self.assertRaisesRegex(ValueError, "symlink"), self.session(resume=True):
            pass

    def test_packet_runner_uses_fixed_tool_and_verified_local_inputs(self):
        (self.checkout / "tools").mkdir()
        for name in ("u4_packet.py", "u4_current.py"):
            shutil.copyfile(TOOLS / name, self.checkout / "tools" / name)
        with self.session() as session:
            fixture = {key: value for key, value in U4_RECORD.items() if key != "synthetic"}
            metadata = session.publish_json("packet", "U4.record", "record.json", fixture)
            self.assertIs(json.loads((self.directory / metadata).read_bytes())["synthetic"], True)
            with patch.object(recorder.subprocess, "run") as child:
                with self.assertRaisesRegex(ValueError, "committed"):
                    session.run_packet("packet", "U4.report", Path("../foreign"))
                child.assert_not_called()
            with patch.object(recorder.subprocess, "run", wraps=subprocess.run) as child:
                output, status = session.run_packet("packet", "U4.report", metadata)
                argv, = child.call_args.args
                self.assertEqual(argv, [sys.executable, "-IB", str(self.checkout / "tools/u4_packet.py"),
                                        str(metadata)])
                self.assertEqual(child.call_args.kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(status, 4)
            self.assertIn(b"SYNTHETIC example", (self.directory / output).read_bytes())
        with self.session(resume=True) as session:
            self.assertEqual(session.files[output]["inputs"],
                             [{"path": str(metadata), "sha256": session.files[metadata]["sha256"]}])
            self.assertEqual(session.report()["packets"], {"U4.report": 4})
            self.assertEqual(session.report()["state"], "unfinished")

    def test_cli_selects_unit_and_preserves_stop(self):
        args = [sys.executable, "-B", str(TOOLS / "session_recorder.py"), "--mode", "synthetic"]
        result = subprocess.run([*args, "--run-dir", str(self.directory), "--unit", "U6", "--stop"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(json.loads(result.stdout)["unit"], "U6")
        resumed = subprocess.run([*args, "--resume", str(self.directory)], capture_output=True, text=True)
        self.assertEqual(resumed.returncode, 3, resumed.stderr)
        self.assertEqual(json.loads(resumed.stdout)["state"], "stopped")


if __name__ == "__main__":
    unittest.main()
