"""Synthetic regressions only. No ShadowBot, app data, or external services required."""

import ast
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

import audit as a


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=tmp.name))
        self.enterContext(
            patch.object(a, "protect", side_effect=lambda b, decrypt=False: b[::-1])
        )
        self.app = str(uuid4())
        self.users = self.home / "ShadowBot" / "users"
        self.robot = self.users / "1" / "apps" / self.app / "xbot_robot"
        (self.robot / ".dev").mkdir(parents=True)
        (self.robot / "package.json").write_text(json.dumps({"uuid": self.app}))
        self.source = self.robot / ".dev" / "main.flow.json"
        self.source.write_bytes(b"{}")
        self.runtime = self.robot / "main.pybx"
        self.runtime.write_bytes(b"compiled")
        self.sig = self.robot / "package.sigstore"
        self.sig.write_bytes(b"marker")
        os.utime(self.runtime, (1000000000, 1000000000))
        os.utime(self.sig, (1000000010, 1000000010))
        self.backup = self.home / "before.dpapi"

    def command(self, *args):
        output = io.StringIO()
        with patch.object(sys, "argv", ["audit.py", *args]), redirect_stdout(output):
            status = a.main()
        return status, [json.loads(line) for line in output.getvalue().splitlines()]

    def test_offline_stops_at_first_warning_without_cli_or_paths(self):
        os.utime(self.runtime, (1000000020, 1000000020))
        with patch.object(a, "cli_reader") as cli:
            status, results = self.command("--preflight", self.app, str(uuid4()))
        cli.assert_not_called()
        self.assertEqual((status, len(results)), (3, 1))
        self.assertTrue(results[0]["stop_batch"])
        self.assertIn("newer", results[0]["reason"])
        self.assertNotIn(self.app, str(results))
        self.assertNotIn(str(self.home), str(results))

    def test_missing_empty_or_ambiguous_cache(self):
        self.assertEqual(self.command("--preflight", str(uuid4()))[0], 3)
        self.sig.write_bytes(b"")
        self.assertEqual(self.command("--preflight", self.app)[0], 3)
        self.sig.unlink()
        self.assertEqual(self.command("--preflight", self.app)[0], 3)
        (self.users / "2" / "apps" / self.app).mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            a.preflight(self.app)

    def test_wrong_package_or_missing_runtime(self):
        self.runtime.unlink()
        with self.assertRaisesRegex(ValueError, "Missing runtime"):
            a.preflight(self.app)
        (self.robot / "package.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "UUID"):
            a.preflight(self.app)

    def test_backup_checked_before_any_studio_call(self):
        call = Mock()
        self.assertEqual(
            self.command("--preflight", self.app, "--backup", str(self.backup))[0], 0
        )
        self.assertEqual(
            self.command("--preflight", self.app, "--guard", str(self.backup))[0], 0
        )
        with self.assertRaises(FileExistsError):
            a.preflight(self.app, backup=self.backup)
        with self.assertRaises(ValueError):
            a.preflight(self.app, backup=self.robot / "unsafe")
        self.source.write_bytes(b"[]")
        with self.assertRaisesRegex(ValueError, "differ"):
            a.capture(call, self.app, self.backup)
        call.assert_not_called()

    def test_live_requires_backup_and_known_clean_editor(self):
        with self.assertRaisesRegex(ValueError, "--guard"):
            self.command("--app-id", self.app, "--cli", str(self.home / "xbot-cli.exe"))
        a.preflight(self.app, backup=self.backup)
        for pending in (True, None):
            call = Mock(
                return_value={
                    "app": {"app_id": self.app, "has_unsaved_changes": pending}
                }
            )
            with self.assertRaisesRegex(ValueError, "edits"):
                a.capture(call, self.app, self.backup)
            call.assert_called_once_with("app", "current")

    def studio(self, *args):
        return {
            ("app", "current"): {
                "app": {"app_id": self.app, "has_unsaved_changes": False}
            },
            ("flow", "list"): {
                "flows": [{"flow_id": "main", "is_main": True, "parameter_count": 0}]
            },
            ("flow", "get"): {
                "flow_id": "main",
                "offset": 1,
                "total_lines": 1,
                "returned_lines": 1,
                "content": "pass",
            },
            ("flow", "params"): {"flow_id": "main", "items": []},
            ("flow", "check"): {"executed": False, "static_errors": []},
        }[args[:2]]

    def test_corrupt_backup_stops_before_cli(self):
        self.backup.write_bytes(b"truncated")
        call = Mock()
        with self.assertRaises(a.zipfile.BadZipFile):
            a.capture(call, self.app, self.backup)
        call.assert_not_called()

    def test_nonzero_cli_exit_cannot_claim_success(self):
        exe = self.home / "xbot-cli.exe"
        exe.touch()
        result = Mock(returncode=1, stdout=b'{"ok":true,"data":{}}')
        with (
            patch.object(a.subprocess, "run", return_value=result),
            self.assertRaisesRegex(ValueError, "CLI failed"),
        ):
            a.cli_reader(exe, self.app)("app", "current")

    def test_first_runtime_rewrite_stops_further_reads(self):
        a.preflight(self.app, backup=self.backup)
        calls = []

        def rewrite(*args):
            calls.append(args[:2])
            if args[:2] == ("flow", "get"):
                self.runtime.write_bytes(b"changed")
            return self.studio(*args)

        with self.assertRaisesRegex(ValueError, "newer"):
            a.capture(rewrite, self.app, self.backup)
        self.assertEqual(calls, [("app", "current"), ("flow", "list"), ("flow", "get")])

    def test_even_failed_scan_checks_for_same_size_changes(self):
        a.preflight(self.app, backup=self.backup)

        def failed(*args):
            self.source.write_bytes(b"[]")
            raise TimeoutError

        with self.assertRaisesRegex(ValueError, "differ"):
            a.capture(failed, self.app, self.backup)

    def test_unchanged_live_capture_and_offline_snapshot(self):
        a.preflight(self.app, backup=self.backup)
        data = a.capture(self.studio, self.app, self.backup)
        self.assertEqual(data["flows"]["main"]["source"], "pass")
        snapshot = self.home / "source.dpapi"
        a.save(snapshot, data)
        self.assertEqual(a.load(snapshot), data)


class ReviewTests(unittest.TestCase):
    def test_exclude_only_standalone_tests(self):
        def flow(name, source="pass", **meta):
            return dict(
                flow_name=name, flow_kind="code", source=source, params=[], **meta
            )

        def call(target):
            return f"xbot_visual.process.run(process={target!r},inputs={{}},outputs=[])"

        snap = {
            "app_id": "a",
            "unsaved": False,
            "flows": {
                "test": flow("单元测试", "invalid("),
                "group": flow("保存样例", group_name="回归测试"),
                "leaf": flow("读取配置", call("dep"), group_name="测试"),
                "dep": flow("单元测试_共享模块", call("leaf")),
                "main": flow("测试", call("dep"), is_main=True),
                "business": flow("过滤测试账号"),
                "other": flow("临时样例"),
            },
            "diagnostic": {
                "static_errors": [{"flow_id": "test"}, {"flow_id": "leaf"}, {}]
            },
        }
        result = a.review(snap)
        self.assertEqual(result["review_count"], 5)
        self.assertEqual([s["id"] for s in result["skipped_tests"]], ["test", "group"])
        self.assertEqual(result["unparsed"], [])
        self.assertEqual(
            [e["flow_id"] for e in result["static_errors"]], ["leaf", None]
        )
        self.assertEqual(result["internal_calls"], 3)
        full = a.review(snap, include_tests=True)
        self.assertEqual(full["review_count"], 7)
        self.assertEqual(full["unparsed"], [["test", "SyntaxError"]])
        self.assertEqual(len(full["static_errors"]), 3)
        custom = a.review(snap, test_flows=["other"], business_flows=["group"])
        self.assertEqual([s["id"] for s in custom["skipped_tests"]], ["test", "other"])
        with self.assertRaises(ValueError):
            a.review(snap, test_flows=["unknown"])
        with self.assertRaises(ValueError):
            a.review(snap, test_flows=["other"], business_flows=["other"])

    def test_new_flow_names_and_wrapped_arguments(self):
        tree = ast.parse("""xbot_visual.process.run(process='xbot_extensions.example',inputs=lambda: {
 '流程名':lambda:'生成明细','流程参数':lambda:{'发票号':num}},outputs=['thread'])
xbot_visual.process.run(process='other',inputs={'错别字':v},outputs=['旧字段'])""")
        flows = {
            "other": {
                "flow_name": "生成明细",
                "params": [{"direction": "In", "name": "发票号"}],
            }
        }
        ok, issue = a.check_calls(tree, "entry", flows)
        self.assertEqual(ok, {"line": 1, "target": "other"})
        self.assertEqual(issue["unexpected"], ["错别字"])
        self.assertEqual(issue["omitted_check_defaults"], ["发票号"])
        self.assertEqual(issue["unknown_outputs"], ["旧字段"])

    def test_path_and_late_binding(self):
        code = "def main(args):\n    if args:\n        total=3\n    say=lambda: total\n"
        self.assertIn((4, "total"), a.visualcheck(code))
        self.assertFalse(
            a.visualcheck(code.replace("if args:", "total=0\n    if args:"))
        )
        self.assertIn(
            (2, "amount"),
            a.visualcheck("def main(args):\n    print(amount)\n    amount=42"),
        )

    def test_new_note_and_renumbering(self):
        note = (
            '    #NOTE(programing.comment.begin): {"block_id":2}\n'
            "    # 提交超时后先核对状态，避免重复下单\n"
            "    #NOTE(programing.comment.end)\n"
        )
        line = '    check(order, _block=("流程", 3, "核对状态"))\n'
        before = {
            "app_id": "a",
            "flows": {"f": {"flow_kind": "visual", "source": line}},
        }
        after = copy.deepcopy(before)
        flow = after["flows"]["f"]
        flow["source"] = note + line.replace(", 3,", ", 4,")
        diff = a.compare(before, after)["f"]
        self.assertTrue(diff["same_outside_notes_and_ordinals"])
        self.assertFalse(diff["same_except_notes_and_ordinals"])
        self.assertTrue(diff["review_comment_targets"])
        self.assertEqual(diff["comment_lines"], [[], [1]])
        flow["parameters"] = ["order"]
        self.assertFalse(
            a.compare(before, after)["f"]["same_outside_notes_and_ordinals"]
        )
        del flow["parameters"]
        flow["source"] = note + line.replace("order", "previous_order")
        self.assertFalse(
            a.compare(before, after)["f"]["same_outside_notes_and_ordinals"]
        )

    def test_comment_moved(self):
        note = '    #NOTE(programing.comment.begin): {"block_id":1}\n    # 核对金额\n    #NOTE(programing.comment.end)\n'
        one = "    check()\n"
        two = "    commit()\n"
        before = {
            "app_id": "a",
            "flows": {"f": {"flow_kind": "visual", "source": note + one + two}},
        }
        after = copy.deepcopy(before)
        after["flows"]["f"]["source"] = one + note + two
        d = a.compare(before, after)["f"]
        self.assertTrue(d["same_except_notes_and_ordinals"])
        self.assertTrue(d["review_comment_targets"])
        after["flows"]["f"]["source"] = two + note + one
        self.assertFalse(
            a.compare(before, after)["f"]["same_outside_notes_and_ordinals"]
        )
        self.assertFalse(
            a.compare(before, after)["f"]["same_except_notes_and_ordinals"]
        )
        after["app_id"] = "b"
        with self.assertRaises(ValueError):
            a.compare(before, after)

    def test_pages_and_stale_source(self):
        def page(*args):
            offset = int(args[4])
            return {
                "flow_id": "f",
                "offset": offset,
                "total_lines": 3,
                "returned_lines": 2 if offset == 1 else 1,
                "content": "a\nb" if offset == 1 else "c\n",
            }

        self.assertEqual(a.read_source(page, "f"), "a\nb\nc\n")
        with self.assertRaises(ValueError):
            a.read_source(lambda *args: dict(page(*args), offset=1), "f")
        with self.assertRaises(ValueError):
            a._capture_flows(lambda *args: {"app": {"app_id": "wrong"}}, "intended")


if __name__ == "__main__":
    unittest.main()
