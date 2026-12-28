"""Offline integration tests with a disposable bare Git remote and two computers."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from autosync import NAME, PREFIX, Sync, local_files, run_daily


class TwoComputers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        cls.top = Path(root.name)
        cls.seed = cls.top / "seed"
        cls.seed.mkdir()
        cls.src = Path(__file__).resolve().parent / PREFIX
        shutil.copytree(
            cls.src, cls.seed / PREFIX, ignore=shutil.ignore_patterns("__pycache__")
        )
        (cls.seed / "README.md").write_text("outside skill")
        cls.env = {
            **os.environ,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        cls.command(cls.seed, "init", "-b", "main")
        cls.command(cls.seed, "add", ".")
        cls.command(
            cls.seed,
            "-c",
            "user.name=Local",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-m",
            "seed",
        )

    @classmethod
    def command(cls, folder, *args):
        return subprocess.check_output(
            ["git", *args], cwd=folder, env=cls.env, stderr=subprocess.STDOUT
        )

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=self.top)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.remote = self.root / "remote.git"
        self.command(self.root, "clone", "--bare", str(self.seed), str(self.remote))
        self.a, self.b = [Sync(self.root / n, str(self.remote)) for n in ("a", "b")]
        for client in (self.a, self.b):
            shutil.copytree(
                self.src, client.folder, ignore=shutil.ignore_patterns("__pycache__")
            )
            self.assertTrue(client.run(0, initialize=True).startswith("unchanged"))

    def change(self, client, value, key="SKILL.md"):
        with (client.folder / key).open("ab") as f:
            f.write(b"\n" + value.encode() + b"\n")

    def test_round_trip_backup_and_scope(self):
        extra = self.a.folder / "private.env"
        extra.write_text("never sync")
        original = local_files(self.b.folder)
        self.change(self.a, "change A")
        self.assertTrue(self.a.run(0).startswith("uploaded"))
        self.assertTrue(self.b.run(0).startswith("downloaded"))
        self.assertEqual(local_files(self.b.folder), local_files(self.a.folder))
        self.assertFalse((self.b.folder / extra.name).exists())
        backups = list((self.b.home / "skill-backups" / NAME).iterdir())
        self.assertEqual(local_files(backups[0]), original)
        self.change(self.b, "change B", "references/review.md")
        self.assertTrue(self.b.run(0).startswith("uploaded"))
        self.assertTrue(self.a.run(0).startswith("downloaded"))
        self.assertTrue(self.a.run(0).startswith("unchanged"))
        self.assertEqual(extra.read_text(), "never sync")
        self.assertEqual(
            self.command(self.remote, "show", "main:README.md"), b"outside skill"
        )
        self.assertEqual(
            self.command(self.remote, "rev-list", "--count", "main").strip(), b"3"
        )

    def test_concurrent_writers(self):
        self.change(self.a, "A")
        self.change(self.b, "B")
        head, remote = self.b.fetch()
        self.a.run(0)
        with self.assertRaisesRegex(ValueError, "push"):
            self.b.upload(head, local_files(self.b.folder), remote)
        with self.assertRaisesRegex(ValueError, "两端"):
            self.b.run(0)
        self.assertTrue((self.b.folder / "SKILL.md").read_bytes().endswith(b"B\n"))
        self.assertEqual(self.a.fetch()[1], local_files(self.a.folder))

    def test_offline_retry_and_initial_mismatch(self):
        self.change(self.a, "new")
        with self.assertRaisesRegex(ValueError, "初次"):
            self.a.run(0, initialize=True)
        with (
            patch.object(self.a, "remote", str(self.root / "offline.git")),
            self.assertRaisesRegex(ValueError, "fetch"),
        ):
            self.a.run(0)
        self.assertTrue(self.a.run(0).startswith("uploaded"))

    def test_invalid_and_deleted_files(self):
        self.change(self.a, "if :", "scripts/audit.py")
        with self.assertRaises(SyntaxError):
            self.a.run(0)
        (self.b.folder / "SKILL.md").unlink()
        with self.assertRaises((ValueError, FileNotFoundError)):
            self.b.run(0)

    def test_secret_and_debounce(self):
        self.change(self.a, "token = 'abcdefghijklmnop'")
        with self.assertRaisesRegex(ValueError, "凭据"):
            self.a.run(0)
        self.change(self.b, "in progress")
        self.assertEqual(self.b.run(120), "pending")

    def test_daily_without_codex(self):
        self.change(self.a, "while closed")
        self.a.run(0)
        self.assertTrue(run_daily(self.b).startswith("downloaded"))
        self.assertEqual(local_files(self.b.folder), local_files(self.a.folder))

    def test_daily_pending(self):
        with (
            patch("autosync.time.sleep") as sleep,
            patch.object(self.a, "run", side_effect=["pending", "uploaded"]),
        ):
            self.assertEqual(run_daily(self.a), "uploaded")
            sleep.assert_called_once_with(16)
        with (
            patch("autosync.time.sleep"),
            patch.object(self.a, "run", return_value="pending"),
            self.assertRaisesRegex(ValueError, "仍在编辑"),
        ):
            run_daily(self.a)

    def test_first_install_and_only_line_endings(self):
        self.b.baseline.unlink()
        self.change(self.b, "diverged")
        with self.assertRaisesRegex(ValueError, "初次"):
            self.b.run(0)
        path = self.a.folder / "SKILL.md"
        path.write_bytes(local_files(self.a.folder)["SKILL.md"].replace(b"\n", b"\r\n"))
        self.assertTrue(self.a.run(0).startswith("unchanged"))


if __name__ == "__main__":
    unittest.main()
