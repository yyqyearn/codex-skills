"""Offline integration tests with a disposable bare Git remote and two computers."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from autosync import (
    NAME,
    PREFIX,
    REMOTE,
    Sync,
    apply_system_proxy,
    local_files,
    run_daily,
)


class ProxyTests(unittest.TestCase):
    def test_scheduled_proxy(self):
        proxy = "http://localhost:10000"
        with (
            patch("autosync.getproxies", return_value={"https": proxy}),
            patch("autosync.proxy_bypass", return_value=False),
        ):
            env = {}
            apply_system_proxy(env, REMOTE)
            self.assertEqual(env["HTTPS_PROXY"], proxy)
            env["HTTPS_PROXY"] = "custom"
            apply_system_proxy(env, REMOTE)
            self.assertEqual(env["HTTPS_PROXY"], "custom")

    def test_skip_bypassed_hosts(self):
        with (
            patch(
                "autosync.getproxies", return_value={"https": "http://localhost:10000"}
            ),
            patch("autosync.proxy_bypass", return_value=True),
        ):
            env = {}
            apply_system_proxy(env, REMOTE)
            self.assertFalse(env)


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

    def publish(self, message):
        # Simulate a maintainer publishing to an isolated local repository.
        work = self.root / "maintainer"
        self.command(self.root, "clone", str(self.remote), str(work))
        with (work / PREFIX / "SKILL.md").open("ab") as f:
            f.write(b"\n" + message.encode() + b"\n")
        self.command(
            work,
            "-c",
            "user.name=Local",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-am",
            "update",
        )
        self.command(work, "push", "origin", "main")

    def test_download_backup_and_scope(self):
        extra = self.a.folder / "private.env"
        extra.write_text("never sync")
        original = local_files(self.a.folder)
        self.publish("remote update")
        for client in (self.a, self.b):
            self.assertTrue(client.run(0).startswith("downloaded"))
            self.assertTrue(client.run(0).startswith("unchanged"))
        self.assertEqual(local_files(self.a.folder), local_files(self.b.folder))
        self.assertFalse((self.b.folder / extra.name).exists())
        backups = list((self.a.home / "skill-backups" / NAME).iterdir())
        self.assertEqual(local_files(backups[0]), original)
        self.assertEqual(extra.read_text(), "never sync")
        self.assertEqual(
            self.command(self.remote, "rev-list", "--count", "main").strip(), b"2"
        )

    def test_never_publish_local_edits(self):
        old = self.a.fetch()
        self.change(self.a, "private edit")
        with self.assertRaisesRegex(ValueError, "本地修改"):
            self.a.run(0)
        self.assertEqual(self.a.fetch(), old)
        with self.assertRaisesRegex(ValueError, "禁止"):
            self.a.git("push")
        self.assertIn(b"private edit", local_files(self.a.folder)["SKILL.md"])

    def test_conflicting_changes(self):
        self.change(self.a, "local")
        self.publish("remote")
        with self.assertRaisesRegex(ValueError, "两端"):
            self.a.run(0)
        self.assertIn(b"local", local_files(self.a.folder)["SKILL.md"])
        self.assertIn(b"remote", self.a.fetch()[1]["SKILL.md"])

    def test_offline_retry_and_initial_mismatch(self):
        self.change(self.a, "new")
        with self.assertRaisesRegex(ValueError, "初次"):
            self.a.run(0, initialize=True)
        with (
            patch.object(self.a, "remote", str(self.root / "offline.git")),
            self.assertRaisesRegex(ValueError, "fetch"),
        ):
            self.a.run(0)
        with self.assertRaisesRegex(ValueError, "本地修改"):
            self.a.run(0)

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
        self.publish("while closed")
        self.a.run(0)
        self.assertTrue(run_daily(self.b).startswith("downloaded"))
        self.assertEqual(local_files(self.b.folder), local_files(self.a.folder))

    def test_daily_pending(self):
        with (
            patch("autosync.time.sleep") as sleep,
            patch.object(self.a, "run", side_effect=["pending", "downloaded"]),
        ):
            self.assertEqual(run_daily(self.a), "downloaded")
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
