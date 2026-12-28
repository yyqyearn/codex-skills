"""Synthetic regressions only. No ShadowBot, app data, or external services required."""

import ast
import copy
import unittest

import audit as a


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
            a.capture(lambda *args: {"app": {"app_id": "wrong"}}, "intended")


if __name__ == "__main__":
    unittest.main()
