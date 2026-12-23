"""Failure-only, strict offline replay and field differences. No scoring/model calls."""
from copy import deepcopy
import json
import threading
from common import SOURCE,read,dump,digest

VERSION="db-diff-v2"
_locks={}
_locks_guard=threading.Lock()
_ABSENT=object()


def field_differences(expected,actual,path="$",limit=10000):
    rows=[]
    truncated=False
    def walk(a,b,p):
        nonlocal truncated
        if len(rows)>=limit:
            truncated=True;return
        if isinstance(a,dict) and isinstance(b,dict):
            for key in sorted(set(a)|set(b)):
                walk(a.get(key,_ABSENT),b.get(key,_ABSENT),p+"["+json.dumps(key,ensure_ascii=False)+"]")
            return
        if isinstance(a,list) and isinstance(b,list):
            for index in range(max(len(a),len(b))):
                walk(a[index] if index<len(a) else _ABSENT,b[index] if index<len(b) else _ABSENT,p+f"[{index}]")
            return
        if a is _ABSENT or b is _ABSENT or type(a)!=type(b) or a!=b:
            rows.append(dict(path=p,expected_exists=a is not _ABSENT,actual_exists=b is not _ABSENT,
                expected=None if a is _ABSENT else a,actual=None if b is _ABSENT else b,
                kind="missing_actual" if b is _ABSENT else "extra_actual" if a is _ABSENT else "type_changed" if type(a)!=type(b) else "changed"))
    walk(expected,actual,path)
    return rows,truncated


def replay_pair(constructor,task,messages,env_kwargs=None):
    """Mirror EnvironmentEvaluator's two isolated environments and strict replay."""
    kwargs=env_kwargs or {}
    state=task.initial_state
    initialization_data=state.initialization_data if state else None
    initialization_actions=state.initialization_actions if state else None
    initial_messages=state.message_history or [] if state else []
    actual=constructor(solo_mode=False,**deepcopy(kwargs))
    actual.set_state(initialization_data=deepcopy(initialization_data),initialization_actions=deepcopy(initialization_actions),
        message_history=list(messages),strict=True)
    expected=constructor(**deepcopy(kwargs))
    expected.set_state(initialization_data=deepcopy(initialization_data),initialization_actions=deepcopy(initialization_actions),
        message_history=deepcopy(initial_messages),strict=True)
    warnings=[]
    for action in task.evaluation_criteria.actions or []:
        try:expected.make_tool_call(tool_name=action.name,requestor=action.requestor,**action.arguments)
        except Exception as exc:
            # Upstream also continues when a reference action raises.
            warnings.append(dict(action_id=action.action_id,tool=action.name,error=str(exc)))
    def snapshot(env):
        return {name:getattr(env,attr).db.model_dump(mode="json") if getattr(env,attr,None) is not None else None
                for name,attr in (("agent_db","tools"),("user_db","user_tools"))}
    hashes=dict(expected=dict(agent=expected.get_db_hash(),user=expected.get_user_db_hash()),
                actual=dict(agent=actual.get_db_hash(),user=actual.get_user_db_hash()))
    return snapshot(expected),snapshot(actual),hashes,warnings


def diagnose(config,task_data,run):
    if ((run.get("reward_info") or {}).get("db_check") or {}).get("db_match") is not False:
        return dict(version=VERSION,status="skipped",reason="DB未判为失败，不进行重放或逐字段比较。")
    if config.get("domain") not in ("retail","airline","telecom"):
        return dict(version=VERSION,status="unsupported",reason="当前只支持平台已适配的文本业务环境。")
    try:
        from tau2.data_model.tasks import Task
        from tau2.data_model.simulation import SimulationRun,TextRunConfig
        from tau2.data_model.language import LanguageTaskInfo
        from tau2.multilingual.runtime import task_context
        from tau2.runner.build import _build_env_kwargs
        from tau2.registry import registry
        task=Task.model_validate(task_data)
        simulation=SimulationRun.model_validate(run)
        text_config=TextRunConfig(domain=config["domain"],language=config.get("language","en"),
            agent=config.get("agent","llm_agent"),seed=run.get("seed"))
        recorded=LanguageTaskInfo.model_validate(run["language_context"]) if run.get("language_context") else None
        context=task_context(text_config,task,context=recorded)
        kwargs=_build_env_kwargs(text_config,task,language_context=context)
        expected,actual,hashes,warnings=replay_pair(registry.get_env_constructor(config["domain"]),task,simulation.messages,kwargs)
        match=hashes["expected"]==hashes["actual"]
        if match:
            return dict(version=VERSION,status="not_reproduced",reason="当前重放的两个终态一致，未复现历史DB失败；请核对源代码或数据版本。",hashes=hashes,warnings=warnings)
        differences,truncated=field_differences(expected,actual)
        return dict(version=VERSION,status="complete",differences=differences,count=len(differences),truncated=truncated,
            hashes=hashes,warnings=warnings,strict_replay=True,recorded_context_verified=recorded is not None,
            note="根据保存的题目、初始条件及工具轨迹严格重放；不重新调用模型。字段路径以agent_db/user_db区分环境。")
    except Exception as exc:
        return dict(version=VERSION,status="error",reason=f"严格重放未完成：{type(exc).__name__}: {exc}")


def cached_diagnosis(path,trial_key,refresh=False):
    runtime=path/'runtime'
    if runtime.is_dir() and SOURCE.resolve()!=runtime.resolve():
        import subprocess,sys,os
        from pathlib import Path
        process=subprocess.run([sys.executable,str(Path(__file__).with_name('db_diff_entry.py')),
                                str(path),trial_key,str(int(refresh))],capture_output=True,text=True,encoding='utf-8',
                               timeout=60,env=dict(os.environ,PYTHONUTF8='1',LITELLM_LOCAL_MODEL_COST_MAP='True'))
        if process.returncode:raise ValueError('版本化环境重放失败：'+process.stderr[-2000:])
        return json.loads(process.stdout)
    # Resolve only existing trial names; no user-controlled path concatenation before lookup.
    files={f.name.removesuffix(".result.json"):f for f in path.glob("*.result.json")}
    if trial_key not in files:raise KeyError("试验结果不存在")
    run=read(files[trial_key])
    if ((run.get("reward_info") or {}).get("db_check") or {}).get("db_match") is not False:
        return dict(version=VERSION,status="skipped",reason="DB未判为失败，不进行重放或逐字段比较。")
    config=read(path/"config.json",{})
    task=next((t["task"] for t in read(path/"tasks.json",[]) if t["id"]==run["task_id"]),None)
    if task is None:return dict(version=VERSION,status="error",reason="缺少该试验的原始题目快照，无法可靠重放。")
    domain=config.get("domain","");language=config.get("language","en")
    sources=[*path.glob("*.result.json"),path/"tasks.json",path/"config.json",__import__("pathlib").Path(__file__),SOURCE/"src/tau2/utils/pydantic_utils.py"]
    for directory in (SOURCE/"src/tau2/domains"/domain,SOURCE/"src/tau2/environment",SOURCE/"src/tau2/multilingual",
                      SOURCE/"data/tau2/domains"/domain,SOURCE/"data/tau2/multilingual"/language):
        sources.extend(f for f in directory.rglob("*") if f.is_file() and f.suffix in (".py",".json",".yaml",".md"))
    revision=digest([VERSION,[(str(f),f.stat().st_mtime_ns,f.stat().st_size) for f in sorted(set(sources)) if f.exists()]])
    file=path/(trial_key+".db-diff.json")
    with _locks_guard:lock=_locks.setdefault(str(file),threading.Lock())
    with lock:
        cache=read(file)
        if cache and cache.get("revision")==revision and not refresh:return cache
        result=dict(**diagnose(config,task,run),revision=revision)
        dump(file,result)
        return result
