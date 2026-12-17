"""Integration checks use only a fresh disposable Git repository."""

from pathlib import Path
import tempfile
import unittest

import workpiece


class WorkpieceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="ticket work ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.code = self.root / "code"
        self.builder = self.root / "builder"
        self.candidate = workpiece.prepare(self.root)

    def test_browser_merges_only_the_checked_commit_and_retries_cleanly(self):
        self.assertFalse((self.code / "shortcuts.js").exists())
        # An uncommitted edit cannot change either the inspected or merged code.
        (self.builder / "shortcuts.js").write_text("throw Error('dirty copy')", encoding="utf-8")
        image = workpiece.evaluate(self.root, self.candidate)
        self.assertEqual(image, self.root / "evidence" / "slash.png")
        original = image.read_bytes()
        self.assertTrue(original.startswith(b"\x89PNG"))
        image.write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, "evidence"):
            workpiece.merge(self.root, self.candidate)
        image.write_bytes(original)
        self.assertFalse((self.code / "shortcuts.js").exists())
        merged = workpiece.merge(self.root, self.candidate)
        self.assertNotEqual(merged, self.candidate)
        self.assertEqual(workpiece._git(self.code, "rev-parse", "HEAD^2"), self.candidate)
        self.assertEqual((self.code / "shortcuts.js").read_bytes(),
                         (workpiece.SOURCE / "shortcuts.js").read_bytes())
        self.assertEqual(workpiece.merge(self.root, self.candidate), merged)

    def test_missing_evidence_or_dirty_main_cannot_merge(self):
        with self.assertRaisesRegex(RuntimeError, "evidence"):
            workpiece.merge(self.root, self.candidate)
        (self.code / "unexpected").touch()
        with self.assertRaisesRegex(RuntimeError, "clean main"):
            workpiece.merge(self.root, self.candidate)
        self.assertFalse((self.code / "shortcuts.js").exists())

    def test_branch_moved_after_build(self):
        workpiece._git(self.builder, "commit", "--allow-empty", "-m", "Different candidate")
        for action in (workpiece.evaluate, workpiece.merge):
            with self.assertRaisesRegex(RuntimeError, "branch changed"):
                action(self.root, self.candidate)

    def test_no_overwrite_or_symbolic_revision(self):
        with self.assertRaises(FileExistsError):
            workpiece.prepare(self.root)
        with self.assertRaises(ValueError):
            workpiece.evaluate(self.root, "HEAD")
        self.assertEqual(workpiece._git(self.builder, "rev-parse", "HEAD"), self.candidate)


if __name__ == "__main__":
    unittest.main()
