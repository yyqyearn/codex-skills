"""List, preview and install individual skills from this checkout. Python 3.10+."""

import argparse
import hashlib
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "skills"


def catalog(root):
    result = {}
    for path in sorted(root.glob("*/*/SKILL.md")):
        folder = path.parent
        name = folder.name
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or name in result:
            raise ValueError(f"无效或重复的 Skill 名称 {name}")
        if any(link(p) for p in (root, folder.parent, folder, path)):
            raise ValueError(f"不支持链接目录 {folder}")
        header = path.read_text(encoding="utf-8-sig").split("---", 2)
        if (
            len(header) != 3
            or header[0].strip()
            or not re.search(
                rf"""(?m)^name:[ \t]*['"]?{re.escape(name)}['"]?[ \t]*$""", header[1]
            )
            or not re.search(r"(?m)^description:[ \t]*\S", header[1])
        ):
            raise ValueError(f"请核对名称与描述 {path}")
        result[name] = folder
    if not result:
        raise ValueError("未找到 skills/<类别>/<名称>/SKILL.md")
    return result


def link(p):
    return p.is_symlink() or (
        os.name == "nt" and p.exists() and bool(p.lstat().st_file_attributes & 0x400)
    )


def inventory(folder):
    if link(folder) or not folder.is_dir():
        raise ValueError(f"需要普通目录 {folder}")
    result = {}
    for p in folder.iterdir():
        if link(p):
            raise ValueError(f"不支持链接 {p}")
        if p.name == "__pycache__" or p.suffix in (".pyc", ".pyo"):
            continue
        if p.is_dir():
            result.update({f"{p.name}/{k}": v for k, v in inventory(p).items()})
        elif p.is_file():
            result[p.name] = hashlib.sha256(p.read_bytes()).digest()
        else:
            raise ValueError(f"不支持此文件 {p}")
    return result


def sync(src, home, apply=False):
    target = home / "skills" / src.name
    if link(target) or (target.exists() and not (target / "SKILL.md").is_file()):
        raise ValueError(f"目标不是普通 Skill 目录 {target}")
    if src.resolve().is_relative_to(
        target.resolve()
    ) or target.resolve().is_relative_to(src.resolve()):
        raise ValueError("仓库与安装位置不能重叠")
    new = inventory(src)
    old = inventory(target) if target.exists() else {}
    for key in sorted(old.keys() | new.keys()):
        if old.get(key) != new.get(key):
            print("+" if key not in old else "-" if key not in new else "~", key)
    if new == old:
        print("已是当前版本", src.name)
        return
    if not apply:
        print("仅预览。确认后加 --apply 执行", target)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    with tempfile.TemporaryDirectory(dir=home) as temp:
        stage = Path(temp) / src.name
        shutil.copytree(
            src,
            stage,
            symlinks=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        )
        if inventory(stage) != new:
            raise ValueError("复制校验失败")
        if old:
            if inventory(target) != old:
                raise ValueError("安装目录已变化，请重新预览")
            backup = (
                home
                / "skill-backups"
                / src.name
                / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            )
            backup.parent.mkdir(parents=True, exist_ok=True)
            target.rename(backup)
            print("旧版备份", backup)
        try:
            stage.rename(target)
        except OSError:
            if backup and not target.exists():
                backup.rename(target)
            raise
    print("已安装", target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="cmd")
    commands.add_parser("list")
    update = commands.add_parser("sync")
    update.add_argument("name")
    update.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").expanduser()
    try:
        skills = catalog(ROOT)
        if args.cmd == "list":
            for name, src in skills.items():
                target = home / "skills" / name
                status = (
                    "未安装"
                    if not target.exists()
                    else ("一致" if inventory(target) == inventory(src) else "有差异")
                )
                print(src.parent.name, name, status, sep=" | ")
        elif args.name in skills:
            sync(skills[args.name], home, args.apply)
        else:
            parser.error("找不到该 Skill，请先执行 list")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
