"""Local agent releases, per-experiment snapshots, and worker registration."""

import hashlib
import importlib.util
import re
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path

from common import ROOT, SOURCE, digest, dump, read

VERSIONS = ROOT / "agents"
DEFAULT_VERSION = "builtin-v1"
_version_lock = threading.Lock()


from agent_versions import describe_directory, _files, runtime_fingerprint
from release_names import allocate, folder, note


def scope(domain):
    if (
        domain not in ("retail", "airline", "telecom")
        or (VERSIONS / domain).is_symlink()
    ):
        raise ValueError("无效客服领域")
    return VERSIONS / domain


def version_directory(version_id, domain):
    path = scope(domain) / folder("agent", version_id)
    if not path.is_dir() or path.is_symlink():
        raise ValueError("客服版本不存在")
    return path


def get_version(version_id, expected_fingerprint=None, *, domain):
    result = describe_directory(version_directory(version_id, domain))
    if result.get("domain") != domain or result.get("ref") != domain + "/" + folder(
        "agent", version_id
    ):
        raise ValueError("客服版本与业务领域不匹配")
    if result["id"] != version_id:
        raise ValueError("Agent 版本目录与清单 ID 不一致")
    if expected_fingerprint and result["fingerprint"] != expected_fingerprint:
        raise ValueError("Agent 版本已在预检后变化，请重新预检")
    return result


def list_versions(domain):
    rows = []
    for directory in sorted(scope(domain).iterdir()):
        if not directory.is_dir() or directory.name.startswith("."):
            continue
        try:
            rows.append(
                dict(
                    **get_version(
                        read(directory / "version.json")["id"], domain=domain
                    ),
                    available=True,
                )
            )
        except (ValueError, TypeError, KeyError) as exc:
            rows.append(
                dict(
                    id=directory.name,
                    name=directory.name,
                    available=False,
                    error=str(exc),
                )
            )
    return sorted(
        rows, key=lambda row: (row["id"] != DEFAULT_VERSION, -row.get("created", 0))
    )


def clone_version(
    base_version,
    name,
    description,
    instructions,
    expected_fingerprint=None,
    policies=None,
    manual="",
    *,
    domain,
    corrections=None,
):
    """Publish a new ID; existing release files are never overwritten by the API."""
    with _version_lock:
        if any(
            not re.fullmatch(r"[a-z][a-z0-9-]{0,19}/" + re.escape(domain), k)
            for k in (policies or {})
        ):
            raise ValueError("只能修改当前业务领域的政策")
        base = get_version(base_version, expected_fingerprint, domain=domain)
        files = _files(version_directory(base_version, domain))
        version_id = allocate("agent", scope(domain), base_version, manual)
        path = scope(domain) / version_id
        path.mkdir()
        for relative, content in files.items():
            target = path / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for policy_path, policy in (policies or {}).items():
            if not re.fullmatch(
                r"(?:[a-z][a-z0-9-]{0,20}/)?(?:retail|airline|telecom)", policy_path
            ):
                raise ValueError("不支持的政策业务域或语言")
            target = path / "policies" / (policy_path + ".md")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(policy, encoding="utf-8")
        if corrections:
            from customer_tools import BATCH
            if domain!="retail" or corrections!=[BATCH]:
                raise ValueError("不支持的客服工具策略")
            dump(path / "customer_tools.json",corrections)
        note(path, name, folder("agent", base_version), description)
        dump(
            path / "version.json",
            dict(
                id=version_id,
                domain=domain,
                ref=domain + "/" + version_id,
                parent_ref=base["ref"],
                name=name.strip(),
                description=description,
                instructions=instructions,
                parent_version=base["id"],
                parent_fingerprint=base["fingerprint"],
                layout_version=2,
                required_files=sorted(_files(path)),
                created=time.time(),
            ),
        )
        return get_version(version_id, domain=domain)


def snapshot_version(version_id, run_directory, expected_fingerprint=None, *, domain):
    """Freeze local version files, and pin shared runtime code before execution."""
    version = get_version(version_id, expected_fingerprint, domain=domain)
    destination = run_directory / "agent_version"
    destination.mkdir()
    for relative, content in _files(version_directory(version_id, domain)).items():
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    version["runtime_fingerprint"] = runtime_fingerprint(destination)
    dump(destination / "version.json", version)
    # Catch concurrent edits between describing the version and reading its files.
    if describe_directory(destination)["fingerprint"] != version["fingerprint"]:
        raise ValueError("Agent 文件在保存快照时发生变化，请重试")
    return version
