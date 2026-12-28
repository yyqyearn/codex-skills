import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from manage import catalog, sync


class ManageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "skills"
        self.home = Path(temp.name) / "home"
        self.src = self.root / "rpa" / "sample"
        self.src.mkdir(parents=True)
        self.target = self.home / "skills" / "sample"
        self.md = "---\nname: sample\ndescription: demo\n---\n"
        (self.src / "SKILL.md").write_text(self.md)
        output = redirect_stdout(StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def test_catalog(self):
        self.assertEqual(catalog(self.root), {"sample": self.src})
        duplicate = self.root / "data" / "sample"
        duplicate.mkdir(parents=True)
        (duplicate / "SKILL.md").write_text(self.md)
        with self.assertRaises(ValueError):
            catalog(self.root)

    def test_preview_update_backup_and_repeat(self):
        sync(self.src, self.home)
        self.assertFalse(self.target.exists())
        sync(self.src, self.home, True)
        local = self.target / "local.txt"
        local.write_text("keep")
        (self.src / "SKILL.md").write_text(self.md + "v2")
        sync(self.src, self.home)
        self.assertEqual(local.read_text(), "keep")
        sync(self.src, self.home, True)
        self.assertFalse(local.exists())
        self.assertEqual((self.target / "SKILL.md").read_text(), self.md + "v2")
        sync(self.src, self.home, True)
        backups = list((self.home / "skill-backups" / "sample").iterdir())
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "local.txt").read_text(), "keep")

    def test_rollback(self):
        sync(self.src, self.home, True)
        (self.src / "SKILL.md").write_text(self.md + "v2")
        rename = Path.rename

        def fail_once(path, dest):
            if dest == self.target and "skill-backups" not in path.parts:
                raise OSError("staging failed")
            return rename(path, dest)

        with patch.object(Path, "rename", fail_once), self.assertRaises(OSError):
            sync(self.src, self.home, True)
        self.assertEqual((self.target / "SKILL.md").read_text(), self.md)

    def test_refuse_unrelated_directory(self):
        self.target.mkdir(parents=True)
        with self.assertRaises(ValueError):
            sync(self.src, self.home, True)
