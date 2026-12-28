"""Synchronize only reviewed Yingdao skill files with a private Git repository."""

import argparse
import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

NAME = "yingdao-audit"
PREFIX = "skills/rpa/" + NAME + "/"
REMOTE = "https://github.com/yyqyearn/codex-skills.git"
FILES = (
    "SKILL.md",
    "agents/openai.yaml",
    "references/review.md",
    "references/studio.md",
    "scripts/audit.py",
    "scripts/test_audit.py",
)
LIMIT = 524288
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def validate(data):
    for key, raw in data.items():
        require(
            0 < len(raw) <= LIMIT and b"\0" not in raw, "异常大小或二进制文件 " + key
        )
        s = raw.decode("utf-8-sig")
        require(
            not re.search(
                r"(?i)(?:github_pat_|gh[pousr]_|sk-[a-zA-Z0-9_-]{25}|-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:token|secret|password|api_key)\s*[:=]\s*['\"a-z0-9_-]{12,})",
                s,
            ),
            "疑似含凭据，停止同步 " + key,
        )
        if key.endswith(".py"):
            ast.parse(s)
    header = data["SKILL.md"].decode("utf-8-sig").split("---", 2)
    require(
        len(header) == 3
        and not header[0].strip()
        and re.search(r"(?m)^name: *yingdao-audit *$", header[1])
        and re.search(r"(?m)^description: *\S", header[1]),
        "SKILL.md 文件头异常",
    )


def plain(path):
    return not path.is_symlink() and not (
        os.name == "nt" and path.lstat().st_file_attributes & 0x400
    )


def local_files(folder):
    for p in (folder.parent, folder):
        require(p.is_dir() and plain(p), "缺少本地目录或存在链接")
    data = {}
    for key in FILES:
        p = folder / key
        require(
            plain(p.parent)
            and plain(p)
            and p.is_file()
            and p.stat().st_nlink == 1
            and p.stat().st_size <= LIMIT,
            "文件缺失、链接或过大 " + key,
        )
        data[key] = p.read_bytes().replace(b"\r\n", b"\n")
    validate(data)
    return data


def fingerprint(data):
    return {k: hashlib.sha256(v).hexdigest() for k, v in data.items()}


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


def needs_sync(sync, active):
    if active:
        return True
    if not sync.baseline.exists():
        return False
    return fingerprint(local_files(sync.folder)) != json.loads(
        sync.baseline.read_text(encoding="utf-8")
    )


class Sync:
    def __init__(self, home, remote=REMOTE, git="git"):
        self.home = home
        self.folder = home / "skills" / NAME
        self.state = home / "skill-sync" / NAME
        self.state.mkdir(parents=True, exist_ok=True)
        self.cache = self.state / "cache.git"
        self.baseline = self.state / "baseline.json"
        self.remote = remote
        self.binary = git

    def git(self, *args, data=None):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never", GIT_ASKPASS="")
        r = subprocess.run(
            [
                self.binary,
                "-c",
                "credential.interactive=false",
                "-c",
                "core.hooksPath=" + str(self.state / "no-hooks"),
                "--git-dir=" + str(self.cache),
                *args,
            ],
            cwd=self.state,
            check=False,
            input=data if data is not None else b"",
            capture_output=True,
            timeout=65,
            env=env,
            creationflags=FLAGS,
        )
        if r.returncode:
            raise ValueError("Git " + args[0] + " 失败，检查网络、授权或远端并发修改")
        return r.stdout

    def fetch(self):
        if not (self.cache / "HEAD").exists():
            self.git("init", "--bare", "--quiet")
        self.git("fetch", "--quiet", "--no-tags", self.remote, "refs/heads/main")
        head = self.git("rev-parse", "FETCH_HEAD").decode().strip()
        files = {}
        for row in self.git("ls-tree", "-r", "-z", head, "--", PREFIX).split(b"\0"):
            if not row:
                continue
            meta, path = row.split(b"\t", 1)
            mode, typ, sha = meta.split()
            name = path.decode().removeprefix(PREFIX)
            require(
                name in FILES and mode == b"100644" and typ == b"blob",
                "远端文件清单有变化，需人工审核",
            )
            require(
                int(self.git("cat-file", "-s", sha.decode())) <= LIMIT, "远端文件过大"
            )
            files[name] = self.git("cat-file", "blob", sha.decode()).replace(
                b"\r\n", b"\n"
            )
        require(set(files) == set(FILES), "远端文件缺失，暂停同步")
        validate(files)
        return head, files

    def upload(self, head, local, remote):
        self.git("read-tree", head)
        for key, raw in local.items():
            if remote[key] == raw:
                continue
            obj = self.git("hash-object", "-w", "--stdin", data=raw).decode().strip()
            self.git(
                "update-index", "--add", "--cacheinfo", "100644", obj, PREFIX + key
            )
        tree = self.git("write-tree").decode().strip()
        commit = (
            self.git(
                "-c",
                "user.name=yyqyearn",
                "-c",
                "user.email=7794969+yyqyearn@users.noreply.github.com",
                "commit-tree",
                tree,
                "-p",
                head,
                "-m",
                "同步影刀审查 Skill",
            )
            .decode()
            .strip()
        )
        require(local_files(self.folder) == local, "上传前本地内容变化")
        self.git("push", "--quiet", self.remote, commit + ":refs/heads/main")
        return commit

    def download(self, local, remote):
        backup = (
            self.home
            / "skill-backups"
            / NAME
            / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        )
        for key in FILES:
            dest = backup / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.folder / key, dest)
        require(
            local_files(backup) == local and local_files(self.folder) == local,
            "备份期间本地有变化",
        )
        for key in FILES:
            if local[key] != remote[key]:
                p = self.folder / key
                require(
                    plain(p) and p.read_bytes() == (backup / key).read_bytes(),
                    "写入前文件已变化",
                )
                atomic(p, remote[key])
        require(local_files(self.folder) == remote, "下载中断或并行编辑，请检查备份")

    def run(self, settle=15, initialize=False):
        local = local_files(self.folder)
        if any(time.time() - (self.folder / k).stat().st_mtime < settle for k in FILES):
            return "pending"
        head, remote = self.fetch()
        before = (
            json.loads(self.baseline.read_text(encoding="utf-8"))
            if self.baseline.exists()
            else {}
        )
        status = "unchanged"
        if local != remote:
            require(before and not initialize, "初次同步两端不同，请先核对并对齐")
            if fingerprint(remote) == before:
                head = self.upload(head, local, remote)
                status = "uploaded"
            elif fingerprint(local) == before:
                self.download(local, remote)
                status = "downloaded"
                local = remote
            else:
                raise ValueError("两端均已修改，保留两端，手动合并后再同步")
        if fingerprint(local) != before:
            atomic(self.baseline, json.dumps(fingerprint(local)).encode())
        return status + " " + head[:10]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scheduled", action="store_true")
    parser.add_argument(
        "--init", action="store_true", help="仅在本地和远端一致时建立基线"
    )
    parser.add_argument("--git", default="git")
    parser.add_argument(
        "--home",
        type=Path,
        default=Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"),
    )
    args = parser.parse_args()
    sync = Sync(args.home.resolve(), git=args.git)
    state = sync.state
    if os.name == "nt":
        import msvcrt

        lock = (state / "lock").open("a+b")
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return 0
    rc = 0
    try:
        if args.scheduled:
            tasks = subprocess.check_output(
                [
                    str(Path(os.environ["SystemRoot"]) / "System32/tasklist.exe"),
                    "/FI",
                    "IMAGENAME eq codex.exe",
                    "/FO",
                    "CSV",
                    "/NH",
                ],
                creationflags=FLAGS,
                timeout=12,
            )
            active = b'"codex.exe"' in tasks.lower()
            if not needs_sync(sync, active):
                return 0
        msg = sync.run(initialize=args.init)
        if args.init and msg == "pending":
            raise ValueError("文件刚修改，请等待 15 秒后再初始化")
    except (ValueError, OSError, subprocess.SubprocessError, SyntaxError) as exc:
        msg = "ERROR " + (str(exc) if type(exc) is ValueError else type(exc).__name__)
        rc = 1
    line = datetime.now().isoformat(timespec="seconds") + " " + msg
    atomic(state / "status.txt", line.encode())
    if sys.stdout:
        print(line)
    return rc


if __name__ == "__main__":
    sys.exit(main())
