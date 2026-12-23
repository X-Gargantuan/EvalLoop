import re
from pathlib import Path

BASE = "builtin-v1"


def prefix(kind):
    return {"tasks": "dataset", "agent": "agent"}.get(kind, "framework")


def folder(kind, key):
    if key == BASE:
        return prefix(kind) + "-v1.0.0"
    if not re.fullmatch(prefix(kind) + r"-v[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", key):
        raise ValueError("无效的版本编号")
    return key


def allocate(kind, root, parent, manual=""):
    old = folder(kind, parent)
    nums = tuple(map(int, old.split("-v")[1].split(".")))
    if manual:
        val = manual.strip().removeprefix("v")
        key = folder(kind, prefix(kind) + "-v" + val)
        n = tuple(map(int, val.split(".")))
        if val != ".".join(map(str, n)) or n <= nums:
            raise ValueError("请输入高于父版本的版本号，如 1.0.1")
        if (root / key).exists():
            raise ValueError("该版本号已存在")
        return key
    a, b, c = nums
    while True:
        c += 1
        key = folder(kind, f"{prefix(kind)}-v{a}.{b}.{c}")
        if not (root / key).exists():
            return key


def note(path, title, parent=None, description=""):
    (path / "CHANGELOG.md").write_text(
        f"# {path.name} · {title}\n\n父版本 {parent or '无'}\n\n{description or title}\n",
        encoding="utf8",
    )
