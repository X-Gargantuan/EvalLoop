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


def version_directory(version_id):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", version_id):
        raise ValueError("无效的 Agent 版本 ID")
    path = VERSIONS / version_id
    if path.is_symlink() or not path.is_dir():
        raise ValueError("Agent 版本不存在")
    return path


def _files(directory):
    files = {}
    for path in sorted(directory.rglob("*")):
        if "__pycache__" in path.parts:
            continue
        if path.is_symlink():
            raise ValueError("Agent 版本不支持符号链接")
        if path.is_file() and path != directory / "version.json":
            files[path.relative_to(directory).as_posix()] = path.read_bytes()
    if "agent.py" not in files:
        raise ValueError("Agent 版本缺少 agent.py 入口")
    return files


def describe_directory(directory):
    manifest = read(directory / "version.json")
    if not manifest or not manifest.get("id") or not manifest.get("name"):
        raise ValueError("Agent 版本清单不完整")
    files = _files(directory)
    missing=[name for name in manifest.get('required_files',[]) if name not in files]
    if missing:raise ValueError('客服版本内容不完整，缺少：'+', '.join(missing[:8]))
    for name, data in files.items():
        if name.endswith(".py"):
            try:compile(data, name, "exec")
            except SyntaxError as exc:
                raise ValueError(f"Agent 代码语法错误：{name}:{exc.lineno} {exc.msg}") from exc
    # Fingerprint executable artifacts and configuration, never volatile timestamps.
    manifest = {k: v for k, v in manifest.items() if k not in ("fingerprint", "runtime_fingerprint")}
    fingerprint = digest([manifest, {name: hashlib.sha256(data).hexdigest()
                                    for name, data in files.items()}])
    return dict(**manifest, fingerprint=fingerprint)


def get_version(version_id, expected_fingerprint=None):
    result = describe_directory(version_directory(version_id))
    if result["id"] != version_id:
        raise ValueError("Agent 版本目录与清单 ID 不一致")
    if expected_fingerprint and result["fingerprint"] != expected_fingerprint:
        raise ValueError("Agent 版本已在预检后变化，请重新预检")
    return result


def list_versions():
    rows = []
    for directory in sorted(VERSIONS.iterdir()):
        if not directory.is_dir() or directory.name.startswith("."):
            continue
        try:
            rows.append(dict(**get_version(directory.name), available=True))
        except ValueError as exc:
            rows.append(dict(id=directory.name, name=directory.name,
                             available=False, error=str(exc)))
    return sorted(rows, key=lambda row: (row["id"] != DEFAULT_VERSION,
                                         -row.get("created", 0)))


def clone_version(base_version, name, description, instructions, expected_fingerprint=None, policies=None,release_id=None):
    """Publish a new ID; existing release files are never overwritten by the API."""
    with _version_lock:
        base = get_version(base_version, expected_fingerprint)
        files = _files(version_directory(base_version))
        version_id = release_id or "agent-" + uuid.uuid4().hex[:16]
        path = VERSIONS / version_id
        path.mkdir()
        for relative, content in files.items():
            target = path / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for domain, policy in (policies or {}).items():
            if not re.fullmatch(r'(?:[a-z][a-z0-9-]{0,20}/)?(?:retail|airline|telecom)',domain):raise ValueError('不支持的政策业务域或语言')
            target=path/'policies'/(domain+'.md');target.parent.mkdir(parents=True,exist_ok=True)
            target.write_text(policy,encoding='utf-8')
        dump(path / "version.json", dict(id=version_id, name=name.strip(),
             description=description, instructions=instructions,
             parent_version=base["id"], parent_fingerprint=base["fingerprint"],
             layout_version=2,required_files=sorted(_files(path)),created=time.time()))
        return get_version(version_id)


def runtime_fingerprint(directory=None):
    # The customer implementation is owned by its release. Shared protocol/LLM
    # dependencies are pinned separately by the experiment's runtime snapshot.
    own=directory/'code/tau2/agent' if directory is not None else SOURCE/'src/tau2/agent'
    paths = [*sorted(own.rglob("*.py")),
             SOURCE / "src/tau2/utils/llm_utils.py", Path(__file__)]
    return digest([(str(Path('src/tau2/agent')/p.relative_to(own)) if p.is_relative_to(own) else
                    str(p.relative_to(SOURCE)) if p.is_relative_to(SOURCE) else 'backend/agent_versions.py', hashlib.sha256(p.read_bytes()).hexdigest())
                   for p in paths])

def ensure_agent_policies():
    """Migrate local releases only; historical experiment snapshots stay untouched."""
    from tau2.multilingual.runtime import load_language,language_environment_kwargs
    from tau2.registry import registry
    for language in (p.name for p in (SOURCE/'data/tau2/multilingual').iterdir() if p.is_dir()):
        for domain in ('retail','airline','telecom'):
            paths=[directory/'policies'/language/(domain+'.md') for directory in VERSIONS.iterdir()
                   if (directory/'version.json').is_file() and read(directory/'version.json').get('layout_version')!=2
                   and not (directory/'policies'/language/(domain+'.md')).exists()]
            if not paths:continue
            try:kwargs=language_environment_kwargs(load_language(language,domain,mode='text'))
            except ValueError:continue # This published language may not support this domain.
            policy=kwargs.get('policy') or registry.get_env_constructor(domain)(**kwargs).get_policy()
            for path in paths:
                path.parent.mkdir(parents=True,exist_ok=True);path.write_text(policy,encoding='utf-8')
    for directory in VERSIONS.iterdir():
        manifest=read(directory/'version.json') if directory.is_dir() else None
        if not manifest or manifest.get('layout_version')==2:continue
        shutil.copytree(SOURCE/'src/tau2/agent',directory/'code/tau2/agent',dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        manifest.update(layout_version=2,required_files=sorted(_files(directory)))
        manifest.pop('fingerprint',None);dump(directory/'version.json',manifest)


def snapshot_version(version_id, run_directory, expected_fingerprint=None):
    """Freeze local version files, and pin shared runtime code before execution."""
    version = get_version(version_id, expected_fingerprint)
    destination = run_directory / "agent_version"
    destination.mkdir()
    for relative, content in _files(version_directory(version_id)).items():
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    version["runtime_fingerprint"] = runtime_fingerprint(destination)
    dump(destination / "version.json", version)
    # Catch concurrent edits between describing the version and reading its files.
    if describe_directory(destination)["fingerprint"] != version["fingerprint"]:
        raise ValueError("Agent 文件在保存快照时发生变化，请重试")
    return version


def register_snapshot(run_directory):
    """Load only this run's saved code; do not read the mutable version directory."""
    from tau2.registry import registry
    directory = run_directory / "agent_version"
    saved = read(directory / "version.json")
    if not saved:
        raise ValueError("缺少 Agent 版本快照")
    version = describe_directory(directory)
    if version["fingerprint"] != saved["fingerprint"]:
        raise ValueError("Agent 快照校验失败")
    if saved["runtime_fingerprint"] != runtime_fingerprint(directory):
        raise ValueError("Agent 共享运行代码在启动后变化，本次执行已阻止")
    name = "platform_" + run_directory.name
    spec = importlib.util.spec_from_file_location(name, directory / "agent.py",
                                                submodule_search_locations=[str(directory)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    if not callable(getattr(module, "create_agent", None)):
        raise ValueError("Agent 入口必须提供 create_agent 函数")

    def factory(tools, domain_policy, **kwargs):
        # Grading tasks include private goals/reference actions: never pass them in.
        kwargs = {key: value for key, value in kwargs.items()
                  if key not in ("task", "audio_native_config", "audio_taps_dir")}
        agent = module.create_agent(tools, domain_policy, **kwargs)
        instructions = saved.get("instructions", "").strip()
        if not instructions:
            return agent
        original_init = agent.get_init_state

        def initial_state(message_history=None):
            from tau2.data_model.message import SystemMessage
            state = original_init(message_history)
            state.system_messages.append(SystemMessage(role="system", content=instructions))
            return state

        agent.get_init_state = initial_state
        return agent

    registry.register_agent_factory(factory, name)
    return name

