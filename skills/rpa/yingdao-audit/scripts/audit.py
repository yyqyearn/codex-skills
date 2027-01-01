"""Offline checks and guarded Studio review. Never run application code."""

import argparse
import ast
import builtins
import dis
import io
import json
import os
import re
import subprocess
import sys
import types
import zipfile
import zlib
from pathlib import Path
from uuid import UUID

FORMAT = "yingdao-review/1"


def require(value, message):
    if not value:
        raise ValueError(message)


def protect(data, decrypt=False):
    # No shell interpolation of user data. No intermediate plaintext files.
    method = "Unprotect" if decrypt else "Protect"
    code = f"""$ErrorActionPreference='Stop'
$m=[IO.MemoryStream]::new()
[Console]::OpenStandardInput().CopyTo($m)
$out=[System.Security.Cryptography.ProtectedData]::{method}($m.ToArray(),$null,'CurrentUser')
[Console]::OpenStandardOutput().Write($out,0,$out.Length)"""
    p = subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-Command", code],
        input=data,
        capture_output=True,
        check=False,
        timeout=90,
    )
    require(
        p.returncode == 0 and p.stdout,
        "Windows DPAPI failed. Check pwsh and Windows user.",
    )
    return p.stdout


def load(path):
    data = json.loads(zlib.decompress(protect(Path(path).read_bytes(), True)))
    require(
        data.get("format") == FORMAT and data.get("flows"),
        "Unsupported or empty snapshot",
    )
    return data


def write_private(path, payload):
    blob = protect(payload)
    require(protect(blob, True) == payload, "Snapshot verification failed")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as f:
        f.write(blob)
    require(protect(target.read_bytes(), True) == payload, "File readback failed")


def save(path, data):
    payload = zlib.compress(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    write_private(path, payload)


def plain(path):
    info = path.lstat()
    require(
        not path.is_symlink() and not getattr(info, "st_file_attributes", 0) & 0x400,
        "Linked cache path. Stop batch.",
    )
    return info


def robot_dir(app_id):
    require(str(UUID(app_id)) == app_id.lower(), "Expected canonical application UUID")
    users = Path(os.environ["LOCALAPPDATA"]) / "ShadowBot" / "users"
    plain(users)
    matches = []
    for user in users.iterdir():
        if not user.name.isdecimal():
            continue
        plain(user)
        apps = user / "apps"
        if not apps.exists():
            continue
        plain(apps)
        folder = apps / app_id
        if folder.exists():
            plain(folder)
            matches.append(folder / "xbot_robot")
    require(len(matches) == 1, "Missing or ambiguous local application. Stop batch.")
    root = matches[0]
    plain(root)
    package = root / "package.json"
    plain(package)
    meta = json.loads(package.read_text(encoding="utf-8-sig"))
    require(isinstance(meta, dict) and meta.get("uuid") == app_id, "Wrong package UUID")
    return root


def runtime_state(root):
    # Timestamps are warning signals only. Only Studio can validate its package.
    files = [root / "package.sigstore", *sorted(root.glob("*.pybx"))]
    require(len(files) > 1, "Missing runtime files. Stop batch.")
    state = {}
    for path in files:
        info = plain(path)
        require(path.is_file() and info.st_size, "Missing or empty runtime/signature")
        state[path.name] = (info.st_size, info.st_mtime_ns)
    signed = state["package.sigstore"][1]
    require(
        all(stamp <= signed for _, stamp in state.values()),
        "Runtime newer than package.sigstore. Stop batch.",
    )
    return state


def robot_files(root):
    for path in root.iterdir():
        plain(path)
        if path.is_dir():
            yield from robot_files(path)
        else:
            require(path.is_file(), "Unexpected cache entry")
            yield path


def verify_robot(root, payload):
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        names = {p.relative_to(root).as_posix() for p in robot_files(root)}
        require(
            sorted(names) == sorted(archive.namelist())
            and all(archive.read(n) == (root / n).read_bytes() for n in names),
            "Local files differ from backup. Stop batch.",
        )


def preflight(app_id, backup=None, guard=None):
    root = robot_dir(app_id)
    state = runtime_state(root)
    if backup:
        require(
            not backup.resolve().is_relative_to(root.parent.resolve()),
            "Keep backups outside the application",
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in robot_files(root):
                archive.write(path, path.relative_to(root).as_posix())
        write_private(backup, buf.getvalue())
        guard = backup
    if guard:
        verify_robot(root, protect(guard.read_bytes(), True))
        require(runtime_state(root) == state, "Runtime changed during verification")
    return len(state) - 1


def capture(call, app_id, guard):
    root = robot_dir(app_id)
    state = runtime_state(root)
    payload = protect(guard.read_bytes(), True)
    verify_robot(root, payload)

    def checked(*args):
        result = call(*args)
        require(runtime_state(root) == state, "Runtime changed. Stop batch.")
        return result

    try:
        return _capture_flows(checked, app_id)
    finally:
        require(robot_dir(app_id) == root, "Local application changed")
        require(runtime_state(root) == state, "Runtime changed. Stop batch.")
        verify_robot(root, payload)


def cli_reader(exe, app_id):
    path = Path(exe).resolve(strict=True)
    require(
        path.name.lower() == "xbot-cli.exe" and path.is_file(),
        "Expected a trusted xbot-cli.exe",
    )
    allowed = {
        ("flow", "check"),
        ("flow", "get"),
        ("flow", "list"),
        ("flow", "params", "list"),
        ("app", "current"),
    }

    def call(*args):
        require(
            any(args[: len(prefix)] == prefix for prefix in allowed),
            "Not a review command",
        )
        p = subprocess.run(
            [str(path), *args, "--expect-app", app_id, "--json"],
            capture_output=True,
            check=False,
            timeout=75,
        )
        r = json.loads(p.stdout or p.stderr)
        if p.returncode or r.get("ok") is not True:
            code = (r.get("error") or {}).get("code", "CLI error")
            if not (
                args[:2] == ("flow", "check")
                and code == "FLOW_STATIC_ERRORS"
                and (r.get("data") or {}).get("static_errors")
            ):
                raise ValueError("CLI failed: " + str(code))
        return r["data"]

    return call


def read_source(call, n):
    pos, total, pages = 1, None, []
    while total is None or pos <= total:
        page = call("flow", "get", n, "--offset", str(pos), "--limit", "2000")
        require(
            page.get("flow_id") == n and page.get("offset") == pos,
            "Wrong flow or page offset",
        )
        if total is None:
            total = page.get("total_lines")
        require(
            isinstance(total, int) and total >= 0 and page["total_lines"] == total,
            "Unsupported/changing source",
        )
        count = page["returned_lines"]
        s = page["content"].replace("\r\n", "\n")
        require(
            0 <= count <= 2000 and (count or total == 0) and pos + count <= total + 1,
            "Truncated source",
        )
        require(
            len(s.splitlines()) == count
            or (s.endswith("\n") and len(s.splitlines()) + 1 == count),
            "Unrecognized line accounting",
        )
        pages.append(s)
        if not total:
            break
        pos += count
        if pos <= total and not s.endswith("\n"):
            pages.append("\n")
    return "".join(pages)


def _capture_flows(call, app_id):
    def current():
        app = call("app", "current")["app"]
        require(app["app_id"] == app_id, "Unexpected Studio application")
        return app.get("has_unsaved_changes")

    def listing():
        data = call("flow", "list")
        rows = data["flows"]
        ids = [row["flow_id"] for row in rows]
        require(
            rows and data.get("total", len(rows)) == len(rows) == len(set(ids)),
            "Incomplete/duplicate flow list",
        )
        require(all(n and not n.startswith("-") for n in ids), "Unsupported flow ID")
        return {
            r["flow_id"]: {
                k: r.get(k)
                for k in (
                    "flow_kind",
                    "flow_name",
                    "group_name",
                    "is_main",
                    "parameter_count",
                )
            }
            for r in rows
        }

    def fetch(n, meta):
        source = read_source(call, n)
        param = call("flow", "params", "list", n)
        require(
            param.get("flow_id") == n
            and len(param["items"]) == meta["parameter_count"],
            "Incomplete parameters",
        )
        return dict(meta, source=source, params=param["items"])

    pending = current()
    require(pending is False, "Pending or unknown edits. Stop batch.")
    rows = listing()
    flows = {n: fetch(n, meta) for n, meta in rows.items()}
    entry = next((n for n, f in rows.items() if f["is_main"]), next(iter(rows)))
    diagnostic = call("flow", "check", entry)
    require(
        diagnostic.get("executed") is False and "static_errors" in diagnostic,
        "Unknown static diagnostic",
    )
    require(
        rows == listing() and pending == current(),
        "Studio changed during scan. Recheck.",
    )
    for n, meta in rows.items():
        require(flows[n] == fetch(n, meta), "Flow changed during scan: " + n)
    require(
        rows == listing() and pending == current(),
        "Studio changed during scan. Recheck.",
    )
    return {
        "format": FORMAT,
        "app_id": app_id,
        "flows": flows,
        "unsaved": pending,
        "diagnostic": diagnostic,
    }


def codewalk(code):
    yield code
    for c in code.co_consts:
        if isinstance(c, types.CodeType):
            yield from codewalk(c)


def bytecheck(s, n):
    code = compile(s, n, "exec")
    defs = {
        ins.argval
        for ins in dis.get_instructions(code)
        if ins.opname.startswith("STORE_")
    }
    errs = []
    for co in codewalk(code):
        for ins in dis.get_instructions(co):
            if (
                ins.opname in ("LOAD_GLOBAL", "LOAD_NAME")
                and ins.argval not in defs
                and ins.argval not in vars(builtins)
                and ins.argval not in ("__file__", "__name__")
            ):
                errs.append(("unresolved", ins.argval, ins.positions.lineno))
            if ins.opname == "LOAD_FAST_CHECK":
                errs.append(("path", ins.argval, ins.positions.lineno))
    return errs


def stores(tree):
    return {
        x.id
        for x in ast.walk(tree)
        if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)
    }


def visualcheck(s):
    tree = ast.parse(s)
    main = next(
        x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == "main"
    )
    issues = set()

    def use(expr, state):
        if not expr:
            return
        local = set()
        for x in ast.walk(expr):
            if isinstance(x, ast.comprehension):
                local.update(stores(x.target))
            if isinstance(x, ast.arg):
                local.add(x.arg)
        for x in ast.walk(expr):
            if (
                isinstance(x, ast.Name)
                and isinstance(x.ctx, ast.Load)
                and x.id not in state | local
            ):
                issues.add((x.lineno, x.id))

    def intersect(branches):
        reachable = [x for x in branches if x is not None]
        return set.intersection(*reachable) if reachable else None

    def seq(stmts, state):
        if state is None:
            return
        state = state.copy()
        for stmt in stmts:
            if state is None:
                break
            if isinstance(stmt, ast.Assign):
                use(stmt.value, state)
                for t in stmt.targets:
                    use(t, state)
                    state.update(stores(t))
            elif isinstance(stmt, ast.If):
                use(stmt.test, state)
                state = intersect([seq(stmt.body, state), seq(stmt.orelse, state)])
            elif isinstance(stmt, (ast.While, ast.For)):
                inside = state.copy()
                if isinstance(stmt, ast.For):
                    use(stmt.iter, state)
                    inside.update(stores(stmt.target))
                else:
                    use(stmt.test, state)
                seq(stmt.body, inside)
                # Generic loops may execute zero times. Retry wrappers are reviewed separately.
                require(not stmt.orelse, "loop else")
            elif isinstance(stmt, ast.Try):
                paths = [seq(stmt.body, state)]
                for h in stmt.handlers:
                    use(h.type, state)
                    result = seq(h.body, state | {h.name})
                    if result is not None:
                        result.discard(h.name)
                    paths.append(result)
                require(not stmt.orelse, "try else")
                if stmt.finalbody:
                    seq(stmt.finalbody, state)
                state = intersect(paths)
            elif isinstance(stmt, ast.AugAssign):
                if stmt.target.id not in state:
                    issues.add((stmt.lineno, stmt.target.id))
                use(stmt.value, state)
            elif isinstance(stmt, (ast.Raise, ast.Continue, ast.Break, ast.Return)):
                use(stmt, state)
                return None
            elif isinstance(stmt, (ast.Expr, ast.Pass)):
                use(stmt, state)
            else:
                raise TypeError(type(stmt).__name__)
        return state

    imports = {
        a.asname or a.name
        for line in tree.body
        if isinstance(line, (ast.Import, ast.ImportFrom))
        for a in line.names
    }
    seq(main.body, imports | set(vars(builtins)) | {"args", "__name__"})
    return sorted(issues)


def unwrap(node):
    return node.body if isinstance(node, ast.Lambda) else node


def literal(n):
    n = unwrap(n)
    return n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else None


def keys(node):
    node = unwrap(node)
    if not isinstance(node, ast.Dict):
        return None
    names = [literal(k) for k in node.keys]
    return None if None in names else set(names)


def check_calls(tree, n, flows):
    result = []
    for c in ast.walk(tree):
        if (
            not isinstance(c, ast.Call)
            or ast.unparse(c.func) != "xbot_visual.process.run"
        ):
            continue
        d = {x.arg: x.value for x in c.keywords}
        target = literal(d.get("process"))
        inputs = unwrap(d.get("inputs"))
        inp = keys(inputs)
        out = unwrap(d.get("outputs"))
        threaded = bool(target not in flows and inp and {"流程名", "流程参数"} <= inp)
        if threaded:
            dic = {literal(k): v for k, v in zip(inputs.keys, inputs.values)}
            ids = [
                i for i, f in flows.items() if f["flow_name"] == literal(dic["流程名"])
            ]
            target = ids[0] if len(ids) == 1 else None
            inp = keys(dic["流程参数"])
        if target and target.startswith("xbot_extensions."):
            continue
        item = {"line": c.lineno, "target": target}
        if target not in flows:
            item["review"] = "dynamic or missing flow"
        else:
            p = flows[target]["params"]
            expected = {v["name"] for v in p if v["direction"] == "In"}
            outputs = {v["name"] for v in p if v["direction"] == "Out"}
            if inp is None:
                item["review"] = "dynamic inputs"
            elif expected != inp:
                item["omitted_check_defaults"] = sorted(expected - inp)
                item["unexpected"] = sorted(inp - expected)
            if not threaded:
                if not isinstance(out, (ast.List, ast.Tuple)):
                    item["review_outputs"] = True
                else:
                    extra = {literal(a) for a in out.elts} - outputs
                    if extra:
                        item["unknown_outputs"] = sorted(extra, key=str)
        result.append(item)
    return result


TEST_LABEL = re.compile(
    r"(?:单元测试|集成测试|回归测试|冒烟测试|测试用例|测试流程|测试专用|测试|"
    r"unit[ _-]?tests?|tests?|test[ _-]?cases?)(?:[ _-]*\d+)?",
    re.IGNORECASE,
)


def test_candidate(flow):
    name = (flow.get("flow_name") or "").strip()
    group = (flow.get("group_name") or "").strip()
    return bool(
        TEST_LABEL.fullmatch(name)
        or TEST_LABEL.fullmatch(group)
        or re.match(
            r"^(?:单元测试|集成测试|回归测试|冒烟测试|unit[ _-]?test)[ _：:.-]+",
            name,
            re.IGNORECASE,
        )
        or re.match(r"^【(?:测试|单元测试|回归测试)】", name)
    )


def review(snap, *, include_tests=False, test_flows=(), business_flows=()):
    flows = snap["flows"]
    d = snap["diagnostic"]
    tests, business = set(test_flows), set(business_flows)
    require((tests | business) <= flows.keys(), "Unknown flow ID in review scope")
    require(
        not (tests & business or (include_tests and tests)), "Conflicting review scope"
    )
    skipped = {
        n
        for n, f in flows.items()
        if not include_tests
        and not f.get("is_main")
        and n not in business
        and (n in tests or test_candidate(f))
    }
    out = {
        "app_id": snap["app_id"],
        "unsaved": snap["unsaved"],
        "flow_count": len(flows),
        "parameter_count": sum(len(f["params"]) for f in flows.values()),
        "static_scope": d.get("scope"),
        "static_checked": d.get("checked", False),
        "inventory": [],
        "review": {},
        "internal_calls": 0,
        "unparsed": [],
    }
    inventory = {
        n: {
            "id": n,
            "name": f["flow_name"],
            "kind": f["flow_kind"],
            "lines": len(f["source"].splitlines()),
        }
        for n, f in flows.items()
    }
    out["inventory"] = list(inventory.values())
    # Process business roots first. Follow dependencies even through test groups.
    pending = [n for n in flows if n not in skipped]
    for n in pending:
        f, info = flows[n], inventory[n]
        s = f["source"]
        try:
            tree = ast.parse(s)
            calls = check_calls(tree, n, flows)
            info["calls"] = [a["target"] for a in calls]
            for target in info["calls"]:
                if target in skipped:
                    skipped.remove(target)
                    pending.append(target)
            out["internal_calls"] += len(calls)
            warnings = bytecheck(s, n)
            visual = visualcheck(s) if f["flow_kind"] == "visual" else []
            notes = [a for a in calls if len(a) > 2]
            if warnings or visual or notes:
                out["review"][n] = {
                    "bytecode": warnings,
                    "visual": visual,
                    "calls": notes,
                }
        except (
            SyntaxError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            RuntimeError,
            StopIteration,
        ) as exc:
            out["unparsed"].append([n, type(exc).__name__])
    out["review_count"] = len(pending)
    out["skipped_tests"] = [
        {"id": n, "name": f["flow_name"]} for n, f in flows.items() if n in skipped
    ]
    # Studio may return app-wide diagnostics. Keep errors of unknown origin visible.
    out["static_errors"] = [
        {k: e.get(k) for k in ("flow_id", "line_no", "code", "severity")}
        for e in d["static_errors"]
        if e.get("flow_id") not in skipped
    ]
    return out


COMMENT = re.compile(
    r"(?m)^ *#NOTE\(programing\.comment\.begin\):[^\n]*\n((?: *#[^\n]*\n)*?) *#NOTE\(programing\.comment\.end\)[ \t]*\n"
)
ORDINAL = re.compile(r'(_block=\("[^"\n]+",\s*)\d+(?=,\s*")')


def anchors(s):
    # Compare surrounding structure even if line numbers change.
    result = []
    for m in COMMENT.finditer(s):
        tail = s[m.end() :].splitlines()
        first = next(
            (
                line
                for line in tail
                if line.strip() and not line.lstrip().startswith("#")
            ),
            "",
        )
        result.append(
            (
                m[1],
                len(first) - len(first.lstrip()),
                ORDINAL.sub(r"\g<1>0", first.strip()),
            )
        )
    return result


def compare(before, after):
    require(before["app_id"] == after["app_id"], "Baseline belongs to another app")
    diffs = {}
    left, right = before["flows"], after["flows"]
    for n in sorted(set(left) | set(right)):
        if n not in left or n not in right:
            diffs[n] = "added" if n in right else "removed"
            continue
        a, b = left[n], right[n]
        if a == b:
            continue
        x, y = a["source"], b["source"]
        changed = sorted(
            k
            for k in (a.keys() | b.keys()) - {"source"}
            if k not in a or k not in b or a[k] != b[k]
        )
        visual = a["flow_kind"] == b["flow_kind"] == "visual"

        def strip(s, visual=visual):
            return ORDINAL.sub(r"\g<1>0", COMMENT.sub("", s)) if visual else s

        same_outside = not changed and strip(x) == strip(y)
        diffs[n] = {
            "metadata": changed,
            "source": x != y,
            "same_outside_notes_and_ordinals": same_outside,
            "same_except_notes_and_ordinals": same_outside
            and COMMENT.findall(x) == COMMENT.findall(y),
            "review_comment_targets": visual and anchors(x) != anchors(y),
            "comment_lines": [
                [s.count("\n", 0, m.start()) + 1 for m in COMMENT.finditer(s)]
                for s in (x, y)
            ],
        }
    return diffs


def main():
    arg = argparse.ArgumentParser(description=__doc__)
    src = arg.add_mutually_exclusive_group(required=True)
    src.add_argument("--app-id", help="Already open Studio application ID")
    src.add_argument("--offline", type=Path, help="Read a prior DPAPI review snapshot")
    src.add_argument(
        "--preflight", nargs="+", metavar="UUID", help="Offline cache triage"
    )
    arg.add_argument(
        "--backup", type=Path, help="New DPAPI xbot_robot ZIP before opening"
    )
    arg.add_argument("--guard", type=Path, help="Compare with a verified robot backup")
    arg.add_argument("--cli", type=Path, help="Absolute path to trusted xbot-cli.exe")
    arg.add_argument(
        "--snapshot", type=Path, help="Create a new encrypted file, never overwrite"
    )
    arg.add_argument("--baseline", type=Path, help="Compare against earlier snapshot")
    arg.add_argument(
        "--include-tests", action="store_true", help="Review test flows too"
    )
    arg.add_argument(
        "--test-flow",
        action="append",
        default=[],
        metavar="ID",
        help="Mark an extra test flow (repeatable)",
    )
    arg.add_argument(
        "--business-flow",
        action="append",
        default=[],
        metavar="ID",
        help="Keep a business flow in scope (repeatable)",
    )
    ns = arg.parse_args()
    if ns.preflight:
        require(
            not (
                ns.cli
                or ns.snapshot
                or ns.baseline
                or ns.include_tests
                or ns.test_flow
                or ns.business_flow
            ),
            "Preflight is offline cache triage only",
        )
        require(
            not (ns.backup and ns.guard)
            and (len(ns.preflight) == 1 or not (ns.backup or ns.guard)),
            "Use --backup or --guard with one UUID",
        )
        for index, app_id in enumerate(ns.preflight, 1):
            try:
                count = preflight(app_id, ns.backup, ns.guard)
            except (
                ValueError,
                KeyError,
                OSError,
                zipfile.BadZipFile,
                subprocess.SubprocessError,
            ) as exc:
                reason = str(exc) if type(exc) == ValueError else type(exc).__name__
                print(
                    json.dumps({"index": index, "stop_batch": True, "reason": reason})
                )
                return 3
            print(
                json.dumps(
                    {"index": index, "runtime_files": count, "stop_batch": False}
                )
            )
        return 0
    require(not ns.backup, "Use --backup with --preflight before opening Studio")
    if ns.offline:
        require(
            not (ns.cli or ns.snapshot or ns.guard),
            "--offline cannot capture live data",
        )
        data = load(ns.offline)
    else:
        require(ns.cli and ns.cli.is_absolute(), "Provide --cli with an absolute path")
        require(ns.guard, "Live reads require --guard from --preflight --backup")
        if ns.snapshot:
            require(not ns.snapshot.exists(), "Snapshot already exists")
            require(
                not ns.snapshot.resolve().is_relative_to(
                    robot_dir(ns.app_id).parent.resolve()
                ),
                "Keep snapshots outside the application",
            )
        data = capture(cli_reader(ns.cli, ns.app_id), ns.app_id, ns.guard)
    out = review(
        data,
        include_tests=ns.include_tests,
        test_flows=ns.test_flow,
        business_flows=ns.business_flow,
    )
    if ns.baseline:
        out["diff"] = compare(load(ns.baseline), data)
    if ns.snapshot:
        save(ns.snapshot, data)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    if (
        out["unparsed"]
        or out["static_errors"]
        or not out["static_checked"]
        or out["static_scope"] != "app"
    ):
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (
        ValueError,
        KeyError,
        OSError,
        TypeError,
        zipfile.BadZipFile,
        subprocess.SubprocessError,
    ) as exc:
        print(
            str(exc) if type(exc) == ValueError else type(exc).__name__, file=sys.stderr
        )
        sys.exit(1)
