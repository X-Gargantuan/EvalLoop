import asyncio,json,os,sqlite3,subprocess,sys,threading,time,uuid
from functools import lru_cache
from contextlib import contextmanager
from typing import Literal,Any
from fastapi import FastAPI,HTTPException,Header
from fastapi.responses import FileResponse,StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,Field
from common import ROOT,SOURCE,STORE,read,dump,digest,tasks_for,task_subset_catalog
from efficiency import trial_metrics,aggregate
from tool_analytics import analyze as analyze_tools
from db_diff import cached_diagnosis
from db_analyst import read_analysis,start_analysis
from customer_releases import DEFAULT_VERSION,list_versions,get_version,clone_version,snapshot_version,version_directory
from component_versions import (KINDS,FIELDS,get_component,list_components,publish_component,content_file,
                               task_rows,validate_components,snapshot_components,build_runtime,read_task_rows,version_task_catalog)
from experiment_reports import load_report,report_file
app=FastAPI(title="EvalLoop")
# Share one ASGI server and retain separate experiment stores.
import importlib.util
sys.path.insert(0, str(ROOT/"iteration"))
_spec = importlib.util.spec_from_file_location("iteration_api",ROOT/"iteration/workbench.py")
_iteration = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_iteration)
app.mount("/api/iteration", _iteration.app)

processes={}
process_lock=threading.Lock()
@contextmanager
def db():
    c=sqlite3.connect(STORE/"platform.sqlite")
    c.row_factory=sqlite3.Row
    try:
        with c:yield c
    finally:c.close()
with db() as con:
    con.execute("CREATE TABLE IF NOT EXISTS experiments (id TEXT PRIMARY KEY,name TEXT,status TEXT,created REAL,config TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS retests (experiment_id TEXT PRIMARY KEY,parent_experiment_id TEXT,task_id TEXT,trial_key TEXT,root_experiment_id TEXT,root_task_id TEXT,created REAL)")
    con.execute("CREATE INDEX IF NOT EXISTS retests_root ON retests(root_experiment_id,root_task_id)")
    con.execute("CREATE TABLE IF NOT EXISTS case_retests (experiment_id TEXT,task_id TEXT,parent_experiment_id TEXT,trial_key TEXT,root_experiment_id TEXT,root_task_id TEXT,created REAL,PRIMARY KEY(experiment_id,task_id))")
    con.execute("INSERT OR IGNORE INTO case_retests SELECT experiment_id,task_id,parent_experiment_id,trial_key,root_experiment_id,root_task_id,created FROM retests")
    con.execute("UPDATE experiments SET status='interrupted' WHERE status IN ('running','stopping')")
class ModelPrice(BaseModel):
    input:float=Field(ge=0)
    output:float=Field(ge=0)
    cached_input:float|None=Field(default=None,ge=0)
from pydantic import model_validator
from frameworks import install, resolve
install(app)

class FrameworkSelection(BaseModel):
    framework_version:str="builtin-v1"

    @model_validator(mode="before")
    @classmethod
    def unify(cls,data):
        if not isinstance(data,dict):return data
        release=data.get("framework_version","builtin-v1")
        ids=("user_version","environment_version","standard_version")
        if any(data.get(k) not in (None,release) for k in ids):
            raise ValueError("模拟用户、环境与标准必须使用同一框架版本")
        return {**data,**{k:release for k in ids}}

class ExperimentConfig(FrameworkSelection):
    name:str=Field(min_length=1,max_length=120)
    domain:Literal["retail","airline","telecom"]="retail"
    language:str="zh"
    subset:str="retail_50"
    task_ids:list[str]=Field(min_length=1)
    agent:str="llm_agent"
    agent_version:str=DEFAULT_VERSION
    agent_version_fingerprint:str|None=Field(default=None,pattern=r"^[0-9a-f]{64}$")
    user_version:str='builtin-v1'
    environment_version:str='builtin-v1'
    tasks_version:str='builtin-v1'
    standard_version:str='builtin-v1'
    version_fingerprints:dict[str,str]=Field(default_factory=dict)
    agent_model:str="deepseek/deepseek-flash"
    user_model:str="deepseek/deepseek-flash"
    judge_model:str="deepseek/deepseek-flash"
    assertion_model:str="deepseek/deepseek-flash"
    analysis_model:str="deepseek/deepseek-flash"
    trials:int=Field(default=1,ge=1,le=20)
    concurrency:int=Field(default=1,ge=1,le=8)
    max_steps:int=Field(default=200,ge=1,le=500)
    seed:int=Field(default=300,ge=0,le=2147483600)
    model_pricing:dict[str,ModelPrice]=Field(default_factory=dict)
def folder(ident):
    with db() as con:row=con.execute("SELECT * FROM experiments WHERE id=?",(ident,)).fetchone()
    if row is None:raise HTTPException(404,"实验不存在")
    return STORE/ident,dict(row)
@lru_cache(maxsize=32)
def available_tasks(domain,language,subset):
    return [dict(id=t.id,canonical_id=cid,task=t.model_dump(mode="json"),
        fingerprint=digest(t.model_dump(mode="json"))) for t,cid in tasks_for(domain,language,subset)]
@app.get("/api/catalog")
def catalog(language:str="zh",domain:str='retail',tasks_version:str='builtin-v1'):
    from tau2.registry import registry
    agents=list(getattr(registry,"_agent_factories",{})) or ["llm_agent"]
    try:
        subsets=version_task_catalog(domain,language,tasks_version)
    except ValueError as exc:raise HTTPException(400,str(exc))
    return dict(agents=[dict(name=a,available=a=="llm_agent") for a in agents],
      domains=[dict(name=p.name,available=p.name in ("retail","airline","telecom")) for p in
        (SOURCE/"data/tau2/domains").iterdir() if p.is_dir()],
      languages=sorted(p.name for p in (SOURCE/"data/tau2/multilingual").iterdir() if p.is_dir()),
      subsets=subsets,
      models=["deepseek/deepseek-flash","deepseek/deepseek-v4-pro","openai/gpt-5.5"],
      credentials={k:bool(os.getenv(k) and not os.getenv(k).startswith("<")) for k in ("DEEPSEEK_API_KEY","OPENAI_API_KEY")})
@app.get("/api/tasks")
def tasks(domain:str="retail",language:str="zh",subset:str="retail_50",tasks_version:str|None=None):
    if domain not in ("retail","airline","telecom") or "/" in subset or "\\" in subset:
        raise HTTPException(400,"不支持的业务域或题集")
    try:return task_rows(domain,language,tasks_version,subset) if tasks_version else available_tasks(domain,language,subset)
    except Exception as exc:raise HTTPException(400,str(exc))
def validate(config):
    resolve(config.domain,config.language,config.framework_version)
    if config.agent!="llm_agent":raise HTTPException(400,"该 Agent 尚未适配")
    try:get_version(config.agent_version,config.agent_version_fingerprint,domain=config.domain)
    except ValueError as exc:raise HTTPException(409,str(exc))
    try:validate_components(config)
    except (ValueError,KeyError) as exc:raise HTTPException(409,str(exc))
    policy=version_directory(config.agent_version,config.domain)/'policies'/config.language/(config.domain+'.md')
    if get_version(config.agent_version,domain=config.domain).get('layout_version')==2 and not policy.is_file():raise HTTPException(409,'客服版本缺少所选语言和业务域的政策副本')
    known={t["id"]:t for t in tasks(config.domain,config.language,config.subset,config.tasks_version)}
    if len(config.task_ids)!=len(set(config.task_ids)) or not set(config.task_ids)<=known.keys():
        raise HTTPException(400,"题目不在所选题集或存在重复")
    for model in (config.agent_model,config.user_model,config.judge_model,config.assertion_model):
        provider=model.split("/")[0]
        key={"deepseek":"DEEPSEEK_API_KEY","openai":"OPENAI_API_KEY"}.get(provider)
        if not key or not os.getenv(key) or os.getenv(key).startswith("<"):
            raise HTTPException(400,f"{provider} 凭据未配置或尚未适配")
    return [known[i] for i in config.task_ids]
@app.post("/api/preflight")
def preflight(config:ExperimentConfig):
    chosen=validate(config)
    version=get_version(config.agent_version,config.agent_version_fingerprint,domain=config.domain)
    return dict(tasks=len(chosen),calls=len(chosen)*config.trials,scope="custom",
        notice="自定义版本、模型与裁判配置；未调用 API 验证密钥",selected=chosen,agent_version=version,framework=resolve(config.domain,config.language,config.framework_version),
        versions=validate_components(config))

class AgentRelease(BaseModel):
    domain:Literal["retail","airline","telecom"]
    semver:str=""
    base_version:str=DEFAULT_VERSION
    base_fingerprint:str
    name:str=Field(min_length=1,max_length=80)
    description:str=Field(default="",max_length=2000)
    instructions:str=Field(default="",max_length=20000)
    policies:dict[str,str]=Field(default_factory=dict)

@app.get("/api/agent-versions")
def agent_catalog(domain:Literal["retail","airline","telecom"]):
    return list_versions(domain)

@app.get("/api/agent-versions/{ident}/policy")
def agent_policy(ident:str,domain:Literal["airline","retail","telecom"],language:str):
    import re
    if not re.fullmatch("[a-z][a-z0-9-]{0,19}",language):raise HTTPException(400,"无效语言")
    try:get_version(ident,domain=domain)
    except ValueError as exc:raise HTTPException(404,str(exc))
    path=version_directory(ident,domain)/"policies"/language/(domain+".md")
    if not path.is_file():raise HTTPException(404,"该版本没有对应政策")
    return {"content":path.read_text(encoding="utf8")}

@app.post("/api/agent-versions")
def publish_agent(body:AgentRelease):
    import re
    if not body.name.strip() or any(not re.fullmatch("[a-z][a-z0-9-]{0,19}/(airline|retail|telecom)",k) or not v.strip() for k,v in body.policies.items()):
        raise HTTPException(400,"请检查版本名称、政策范围和内容")
    try:return clone_version(body.base_version,body.name,body.description,body.instructions,body.base_fingerprint,body.policies,body.semver,domain=body.domain)
    except ValueError as exc:raise HTTPException(409,str(exc))

class ComponentRequest(BaseModel):
    semver:str=""
    domain:Literal['retail','airline','telecom']='retail'
    language:str='zh'
    base_version:str='builtin-v1'
    name:str=Field(min_length=1,max_length=80)
    description:str=Field(default='',max_length=2000)
    content:Any=None
    subsets:dict[str,list[str]]|None=None
    base_fingerprint:str|None=None

@app.get('/api/component-versions/{kind}')
def component_catalog(kind:str,domain:str='retail',language:str='zh'):
    if kind!="tasks":raise HTTPException(400,"请使用完整评测框架")
    try:return list_components(kind,domain,language)
    except ValueError as exc:raise HTTPException(400,str(exc))

@app.get('/api/component-versions/{kind}/{ident}')
def component_content(kind:str,ident:str,domain:str='retail',language:str='zh'):
    try:
        value,directory=get_component(kind,domain,language,ident)
        return dict(**value,content=read_task_rows(directory) if kind=='tasks' else read(directory/content_file(kind)),
                    subsets=read(directory/'subsets.json') if kind=='tasks' else None,local_path=str(directory))
    except ValueError as exc:raise HTTPException(400,str(exc))

@app.post('/api/component-versions/{kind}')
def create_component(kind:str,request:ComponentRequest):
    if kind!="tasks":raise HTTPException(400,"请发布完整评测框架")
    try:return publish_component(kind,request.domain,request.language,request.base_version,
                request.name,request.description,request.content,request.base_fingerprint,request.subsets,manual=request.semver)
    except (ValueError,TypeError,KeyError) as exc:raise HTTPException(400,str(exc))

def results(path):
    runs=[dict(key=p.name.removesuffix(".result.json"),**read(p)) for p in sorted(path.glob("*.result.json"))]
    errors=[dict(key=p.name.removesuffix(".error.json"),**read(p)) for p in sorted(path.glob("*.error.json"))]
    return runs,errors
_event_cache={}
_event_lock=threading.Lock()
def read_events(path):
    file=path/"events.jsonl"
    if not file.exists():return []
    stamp=(file.stat().st_mtime_ns,file.stat().st_size)
    with _event_lock:
        cached=_event_cache.get(str(file))
        if cached and cached[0]==stamp:return cached[1]
        values=[]
        for line in file.read_text(encoding="utf-8").splitlines():
            try:values.append(json.loads(line))
            except json.JSONDecodeError:pass
        _event_cache[str(file)]=(stamp,values)
        return values
def execution_data(path,runs,errors,events):
    by_trial={}
    for event in events:
        if event.get("trial") not in (None,"setup"):
            by_trial.setdefault(event["trial"],[]).append(event)
    records={r["key"]:(r,None) for r in runs}
    records.update({e["key"]:(None,e) for e in errors})
    for key in by_trial:records.setdefault(key,(None,None))
    rows=[]
    for key,(run,error) in records.items():
        metric=read(path/(key+".efficiency.json"))
        if not metric:metric=trial_metrics(run,by_trial.get(key,[]),error)
        if metric["outcome"]=="running" and (path/"finished.json").exists():metric["outcome"]="unscored"
        task_id,_,index=key.rpartition("__")
        rows.append(dict(key=key,task_id=(run or error or {}).get("task_id",next((e["payload"]["task_id"] for e in by_trial.get(key,[]) if e["type"]=="trial_started"),task_id)),trial=(run or {}).get("trial",int(index) if index.isdigit() else 0),**metric))
        if run is not None:
            run["efficiency"]=metric
            run.setdefault("trial",0)
    rows.sort(key=lambda r:by_trial.get(r["key"],[{}])[0].get("timestamp",float("inf")))
    return rows
def summary(row,loaded=None):
    row["config"]=json.loads(row["config"])
    path=STORE/row["id"]
    row["agent_version_info"]=read(path/"agent_version/version.json",dict(
        id=row["config"].get("agent_version",DEFAULT_VERSION),name="τ 默认客服 · 历史记录",
        fingerprint=None,legacy=True))
    row["origin"]=read(path/"origin.json")
    row['versions']=read(path/'versions.json',{})
    row['framework']=read(path/'framework.json',dict(name="τ 原版框架",id="builtin-v1"))
    runs,errors,events=loaded if loaded is not None else (*results(path),read_events(path))
    efficiencies=execution_data(path,runs,errors,events)
    scores=[r["reward_info"]["reward"] for r in runs if r.get("reward_info")]
    row.update(scored=len(scores),errors=len(errors),planned=len(row["config"]["task_ids"])*row["config"]["trials"],
        reward=sum(scores)/len(scores) if scores else None,passed=sum(s>=1 for s in scores),
        elapsed=read(path/"finished.json",{}).get("time",time.time())-row["created"])
    row["statistics"]=dict(
        tool_calls=sum(len(m.get("tool_calls") or []) for r in runs for m in r.get("messages",[]) if m.get("role")=="assistant"),
        tool_errors=sum(bool(m.get("error")) for r in runs for m in r.get("messages",[]) if m.get("role")=="tool"),
        mean_duration=sum(r.get("duration") or 0 for r in runs)/len(runs) if runs else None,
        dimensions={key:dict(
            executed=sum(bool(r.get("reward_info",{}).get(field)) and key in r["reward_info"].get("reward_basis",[]) for r in runs),
            passed=sum(bool(r.get("reward_info",{}).get(field)) and key in r["reward_info"].get("reward_basis",[]) and r["reward_info"]["reward_breakdown"].get(key)==1 for r in runs),
            empty=sum(key in r.get("reward_info",{}).get("reward_basis",[]) and not r["reward_info"].get(field) for r in runs))
            for key,field in (("DB","db_check"),("COMMUNICATE","communicate_checks"),("NL_ASSERTION","nl_assertions"),("ENV_ASSERTION","env_assertions"),("ACTION","action_checks"))})
    row["efficiency"]=aggregate(efficiencies)
    row["tool_summary"]=analyze_tools(runs,errors,events,row["status"] not in ("running","stopping"))["summary"]
    return row
@app.get("/api/experiments")
def experiments():
    with db() as con:rows=con.execute("SELECT * FROM experiments ORDER BY created DESC").fetchall()
    return [summary(dict(row)) for row in rows]
@app.post("/api/experiments")
def create(config:ExperimentConfig):
    chosen=validate(config)
    return start_experiment(config,chosen)

def start_experiment(config,chosen,origin=None):
    with process_lock:
        if any(p.poll() is None for p in processes.values()):raise HTTPException(409,"已有实验运行")
        ident=uuid.uuid4().hex;path=STORE/ident;path.mkdir()
        release=resolve(config.domain,config.language,config.framework_version)
        dump(path/'framework.json',release)
        config=config.model_copy(update=dict(version_fingerprints={**config.version_fingerprints,**release['pins']}))
        try:version=snapshot_version(config.agent_version,path,config.agent_version_fingerprint,domain=config.domain)
        except ValueError as exc:raise HTTPException(409,str(exc))
        try:
            versions=snapshot_components(config,path)
            runtime=build_runtime(path,config)
        except ValueError as exc:raise HTTPException(409,str(exc))
        config=config.model_copy(update={"agent_version_fingerprint":version["fingerprint"],
                                         'version_fingerprints':{k:v['fingerprint'] for k,v in versions.items()}})
        payload=config.model_dump()
        payload["agent_ref"]=version["ref"]
        dump(path/"config.json",payload);dump(path/"tasks.json",chosen)
        dump(path/"source.json",dict(version="v2.0.0",source=str(SOURCE),
            config_sha256=digest((SOURCE/"src/tau2/config.py").read_text(encoding="utf-8")),mode="custom",
            tasks_sha256=digest(chosen),agent_version=version["id"],agent_fingerprint=version["fingerprint"]))
        if origin:
            origin=dict(origin)
            language_context=origin.pop("language_context",None)
            if language_context:dump(path/"retest_context.json",language_context)
            sources=origin.pop('sources',None)
            if sources:dump(path/'retest_sources.json',sources)
            dump(path/"origin.json",origin)
        with db() as con:
            con.execute("INSERT INTO experiments VALUES(?,?,?,?,?)",
                (ident,config.name,"running",time.time(),json.dumps(payload)))
            if origin:
                for task_id,source in (sources or {origin['task_id']:origin}).items():
                    con.execute('INSERT INTO case_retests VALUES(?,?,?,?,?,?,?)',(
                        ident,task_id,origin['experiment_id'],source['trial_key'],source['root_experiment_id'],source.get('root_task_id',task_id),time.time()))
        log=(path/"worker.log").open("w",encoding="utf-8")
        env=dict(os.environ,PYTHONUTF8="1",PYTHONPATH=str(SOURCE/"src"))
        try:process=subprocess.Popen([sys.executable,str(ROOT/"backend/worker_entry.py"),ident],cwd=SOURCE,env=env,stdout=log,stderr=log)
        except Exception as exc:
            dump(path/"finished.json",dict(time=time.time(),error=str(exc)))
            with db() as con:con.execute("UPDATE experiments SET status='failed' WHERE id=?",(ident,))
            raise HTTPException(500,"实验进程启动失败，请查看实验记录") from exc
        finally:log.close()
        processes[ident]=process
        def watch():
            code=process.wait()
            state="stopped" if (path/"stop").exists() else ("completed" if code==0 else "failed")
            dump(path/"finished.json",dict(time=time.time(),exit_code=code))
            with db() as con:con.execute("UPDATE experiments SET status=? WHERE id=?",(state,ident))
        threading.Thread(target=watch,daemon=True).start()
    return dict(id=ident)
class RetestRequest(FrameworkSelection):
    trial_key:str=Field(min_length=1,max_length=200)
    name:str|None=Field(default=None,min_length=1,max_length=120)
    agent_version:str=DEFAULT_VERSION
    agent_version_fingerprint:str|None=Field(default=None,pattern=r"^[0-9a-f]{64}$")
    user_version:str|None=None
    environment_version:str|None=None
    tasks_version:str|None=None
    standard_version:str|None=None
    version_fingerprints:dict[str,str]=Field(default_factory=dict)

def prepare_retest(ident,task_id,request):
    path,row=folder(ident)
    saved=next((t for t in read(path/"tasks.json",[]) if t["id"]==task_id),None)
    if saved is None:raise HTTPException(404,"原实验中没有这道题")
    files={p.name.removesuffix(suffix):p for suffix in (".result.json",".error.json") for p in path.glob("*"+suffix)}
    if request.trial_key not in files:raise HTTPException(400,"请先选择一次已结束的原题试验")
    trial=read(files[request.trial_key])
    trial_task,_,trial_index=request.trial_key.rpartition("__")
    if trial.get("task_id",trial_task)!=task_id or not trial_index.isdigit():
        raise HTTPException(400,"原始试验与题目不匹配")
    previous=json.loads(row["config"])
    if request.name is not None and not request.name.strip():raise HTTPException(400,'实验名称不能为空')
    seed=trial.get("seed")
    if seed is None:seed=previous.get("seed",300)+int(trial_index)
    config=ExperimentConfig.model_validate({**previous,"name":request.name.strip() if request.name is not None else ("单题重测 · "+task_id+" · "+row["name"])[:120],
        "task_ids":[task_id],"subset":"version_all","trials":1,"concurrency":1,"seed":seed,
        "framework_version":request.framework_version,"agent_version":request.agent_version,"agent_version_fingerprint":request.agent_version_fingerprint,
        **{field:getattr(request,field) or previous.get(field,'builtin-v1') for field in FIELDS.values()},
        'version_fingerprints':request.version_fingerprints})
    chosen=validate(config)
    task_changed=digest(saved["task"])!=digest(chosen[0]["task"])
    if task_changed and request.tasks_version is None:
        raise HTTPException(409,"当前题目与原始快照不同，已阻止重测以免混用题目版本")
    if trial.get("language_context") and not task_changed and not (path/'runtime').is_dir() and request.environment_version is None and request.tasks_version is None:
        try:
            from tau2.data_model.tasks import Task
            from tau2.data_model.language import LanguageTaskInfo
            from tau2.data_model.simulation import TextRunConfig
            from tau2.multilingual.runtime import task_context
            task_context(TextRunConfig(domain=config.domain,language=config.language,seed=seed),
                Task.model_validate(saved["task"]),context=LanguageTaskInfo.model_validate(trial["language_context"]))
        except Exception as exc:raise HTTPException(409,"原题业务场景版本校验失败："+str(exc))
    with db() as con:parent=con.execute('SELECT * FROM case_retests WHERE experiment_id=? AND task_id=?',(ident,task_id)).fetchone()
    parent=dict(parent) if parent else read(path/"origin.json",{})
    origin=dict(experiment_id=ident,task_id=task_id,trial_key=request.trial_key,
                root_experiment_id=parent.get("root_experiment_id",ident),
                root_task_id=parent.get("root_task_id",task_id),
                language_context=trial.get("language_context") if not task_changed else None,
                task_changed=task_changed)
    return config,chosen,origin

@app.post("/api/experiments/{ident}/tasks/{task_id}/retest-preflight")
def retest_preflight(ident:str,task_id:str,request:RetestRequest):
    config,chosen,origin=prepare_retest(ident,task_id,request)
    return dict(config=config.model_dump(),selected=chosen,origin={k:v for k,v in origin.items() if k!="language_context"},tasks=1,calls=1,
                agent_version=get_version(config.agent_version,config.agent_version_fingerprint,domain=config.domain),framework=resolve(config.domain,config.language,config.framework_version),
                versions=validate_components(config),
                notice="仅运行这道题一次；沿用原模型、裁判与随机种子。所选用户、环境、题目和标准版本独立保存；版本变化时不视为相同评测条件。")

@app.post("/api/experiments/{ident}/tasks/{task_id}/retests")
def create_retest(ident:str,task_id:str,request:RetestRequest):
    config,chosen,origin=prepare_retest(ident,task_id,request)
    return start_experiment(config,chosen,origin)

@app.get("/api/experiments/{ident}/tasks/{task_id}/retests")
def retest_history(ident:str,task_id:str):
    path,_=folder(ident)
    if not any(t["id"]==task_id for t in read(path/"tasks.json",[])):raise HTTPException(404,"题目不存在")
    with db() as con:relation=con.execute('SELECT * FROM case_retests WHERE experiment_id=? AND task_id=?',(ident,task_id)).fetchone()
    origin=dict(relation) if relation else read(path/"origin.json",{})
    root_id=origin.get("root_experiment_id",ident)
    root_task=origin.get("root_task_id",task_id)
    with db() as con:
        rows=con.execute("SELECT e.* FROM experiments e JOIN case_retests r ON e.id=r.experiment_id WHERE r.root_experiment_id=? AND r.root_task_id=? ORDER BY r.created DESC",(root_id,root_task)).fetchall()
    items=[]
    for row in rows:
        item=summary(dict(row));runs,errors=results(STORE/row['id'])
        scores=[r['reward_info']['reward'] for r in runs if r.get('task_id')==task_id and r.get('reward_info')]
        item.update(case_reward=sum(scores)/len(scores) if scores else None,
                    case_errors=sum(r.get('task_id',r['key'].rpartition('__')[0])==task_id for r in errors))
        items.append(item)
    return dict(root_experiment_id=root_id,root_task_id=root_task,items=items)

class BulkRetestRequest(RetestRequest):
    trial_key:str=''
    include_runtime_errors:bool=True
    task_ids:list[str]|None=None

def failed_candidates(ident,include_runtime_errors=True):
    path,row=folder(ident)
    if row['status'] in ('running','stopping'):raise HTTPException(409,'请等待来源实验结束后再批量重测')
    runs,errors=results(path);candidates={}
    for record in runs+(errors if include_runtime_errors else []):
        score=record.get('reward_info')
        failed=bool(score and score.get('reward',1)<1)
        is_error='error' in record and not score
        if not failed and not is_error:continue
        task_id=record.get('task_id',record['key'].rpartition('__')[0])
        suffix='.error.json' if is_error else '.result.json'
        stamp=(path/(record['key']+suffix)).stat().st_mtime_ns
        if task_id not in candidates or stamp>candidates[task_id][0]:candidates[task_id]=(stamp,record)
    return path,row,candidates

@app.get('/api/experiments/{ident}/failed-retest-candidates')
def failed_retest_candidates(ident:str):
    path,_,candidates=failed_candidates(ident)
    items=[]
    for task in read(path/'tasks.json',[]):
        if task['id'] not in candidates:continue
        record=candidates[task['id']][1];score=record.get('reward_info')
        scenario=task['task'].get('user_scenario') or {}
        instructions=scenario.get('instructions') or {}
        items.append(dict(task_id=task['id'],canonical_id=task.get('canonical_id'),trial_key=record['key'],
                          kind='score_failed' if score else 'runtime_error',reward=score.get('reward') if score else None,
                          reason_for_call=instructions.get('reason_for_call','') if isinstance(instructions,dict) else str(instructions),
                          error=record.get('error')))
    return dict(items=items)

def prepare_failed_retest(ident,request):
    path,row,candidates=failed_candidates(ident,request.include_runtime_errors)
    if request.task_ids is not None:
        wanted=set(request.task_ids)
        if not wanted:raise HTTPException(400,'请至少选择一道失败题目')
        if wanted-set(candidates):raise HTTPException(400,'所选题目不在当前可重测的失败题目中，请刷新列表')
        candidates={key:value for key,value in candidates.items() if key in wanted}
    if not candidates:raise HTTPException(400,'没有符合条件的未通过或运行出错题目')
    selected=[];sources={};config=None
    for task in read(path/'tasks.json',[]):
        if task['id'] not in candidates:continue
        original=candidates[task['id']][1]
        single=RetestRequest.model_validate({**request.model_dump(),'trial_key':original['key']})
        config,chosen,source=prepare_retest(ident,task['id'],single)
        selected.extend(chosen);sources[task['id']]={**source,'seed':config.seed}
    name=request.name.strip() if request.name is not None else ('错误任务一次重测 · '+row['name'])[:120]
    if not name:raise HTTPException(400,'实验名称不能为空')
    config=config.model_copy(update={'name':name,
                                    'task_ids':[t['id'] for t in selected],'trials':1})
    return config,selected,dict(kind='failed_batch',experiment_id=ident,
                              task_ids=config.task_ids,sources=sources)

@app.post('/api/experiments/{ident}/failed-retest-preflight')
def failed_retest_preflight(ident:str,request:BulkRetestRequest):
    config,selected,origin=prepare_failed_retest(ident,request)
    return dict(config=config.model_dump(),tasks=len(selected),calls=len(selected),
                task_ids=config.task_ids,selected=selected,versions=validate_components(config),
                agent_version=get_version(config.agent_version,config.agent_version_fingerprint,domain=config.domain),framework=resolve(config.domain,config.language,config.framework_version),
                notice='按题目去重，每题一次；包含评分未通过'+('和运行错误' if request.include_runtime_errors else '')+'，不包含未运行/未评分题。多次失败取最近一次失败记录的种子。')

@app.post('/api/experiments/{ident}/failed-retests')
def create_failed_retest(ident:str,request:BulkRetestRequest):
    config,selected,origin=prepare_failed_retest(ident,request)
    return start_experiment(config,selected,origin)

@app.get("/api/experiments/{ident}")
def detail(ident:str):
    path,row=folder(ident);runs,errors=results(path);events=read_events(path)
    efficiencies=execution_data(path,runs,errors,events)
    log=(path/"worker.log").read_text(encoding="utf-8",errors="replace")[-12000:] if (path/"worker.log").exists() else ""
    for key in ("DEEPSEEK_API_KEY","OPENAI_API_KEY"):
        if os.getenv(key):log=log.replace(os.getenv(key),"[REDACTED]")
    tool_data=analyze_tools(runs,errors,events,row["status"] not in ("running","stopping"))
    payload=summary(row,(runs,errors,events))
    from reliability import summarize
    payload["reliability"]=summarize(payload["config"]["task_ids"],payload["config"]["trials"],runs,errors)
    domain=payload["config"]["domain"]
    tasks=read(path/"tasks.json",[])
    if domain=="airline":
        from airline_results import analyze
        payload["airline"]=analyze(runs,tasks)
    elif domain=="telecom":
        from telecom_results import analyze
        payload["telecom"]=analyze(runs,errors,events,row["status"] not in ("running","stopping"))
    return dict(**payload,tasks=tasks,runs=runs,trial_errors=errors,efficiency_trials=efficiencies,tool_analytics=tool_data,
        events=events,log=log,source=read(path/"source.json",{}))
@app.get("/api/experiments/{ident}/events")
async def events(ident:str,after:int=0,last_event_id:str|None=Header(default=None)):
    if last_event_id and last_event_id.isdigit():after=max(after,int(last_event_id))
    path,_=folder(ident)
    async def stream():
        cursor=after
        offset=0
        log=path/"events.jsonl"
        while True:
            _,row=folder(ident)
            if log.exists():
                with log.open("rb") as stream_file:
                    stream_file.seek(offset)
                    for line in stream_file:
                        if not line.endswith(b"\n"):break
                        offset+=len(line)
                        event=json.loads(line)
                        if event["seq"]>cursor:
                            cursor=event["seq"]
                            yield f"id: {cursor}\ndata: {json.dumps(event,ensure_ascii=False)}\n\n"
            if row["status"] not in ("running","stopping"):
                yield 'event: finished\ndata: {}\n\n';return
            yield ": heartbeat\n\n"
            await asyncio.sleep(1)
    return StreamingResponse(stream(),media_type="text/event-stream")

@app.get("/api/experiments/{ident}/analysis-report")
def experiment_report(ident:str):
    path,_=folder(ident)
    try:return load_report(path,ident)
    except ValueError as exc:raise HTTPException(400,str(exc))

@app.get("/api/experiments/{ident}/analysis-report/markdown")
def experiment_report_markdown(ident:str,download:bool=False):
    directory,_=folder(ident)
    try:path=report_file(directory)
    except ValueError as exc:raise HTTPException(400,str(exc))
    if path is None:raise HTTPException(404,"该实验尚无分析报告")
    return FileResponse(path,media_type="text/markdown; charset=utf-8" if download else "text/plain; charset=utf-8",
                        filename="experiment-analysis.md",content_disposition_type="attachment" if download else "inline",
                        headers={"X-Content-Type-Options":"nosniff","Cache-Control":"no-cache"})
@app.get("/api/experiments/{ident}/trials/{trial_key}/db-diff")
def database_difference(ident:str,trial_key:str,refresh:bool=False):
    path,_=folder(ident)
    try:return cached_diagnosis(path,trial_key,refresh)
    except KeyError as exc:raise HTTPException(404,str(exc))
class AnalystRequest(BaseModel):
    model:str|None=Field(default=None,max_length=200)
    force:bool=False
    max_tokens:int=Field(default=8192,ge=2048,le=32768)
@app.get("/api/experiments/{ident}/trials/{trial_key}/db-analysis")
def database_analysis(ident:str,trial_key:str):
    path,_=folder(ident)
    try:return read_analysis(path,trial_key)
    except KeyError as exc:raise HTTPException(404,str(exc))
@app.post("/api/experiments/{ident}/trials/{trial_key}/db-analysis")
def generate_database_analysis(ident:str,trial_key:str,request:AnalystRequest):
    path,_=folder(ident)
    try:return start_analysis(path,trial_key,request.model,request.force,request.max_tokens)
    except KeyError as exc:raise HTTPException(404,str(exc))
    except ValueError as exc:raise HTTPException(400,str(exc))
@app.post("/api/experiments/{ident}/stop")
def stop(ident:str):
    path,row=folder(ident);process=processes.get(ident)
    if not process or process.poll() is not None:return dict(status=row["status"])
    (path/"stop").touch()
    with db() as con:con.execute("UPDATE experiments SET status='stopping' WHERE id=?",(ident,))
    def finish():
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            if os.name=="nt":subprocess.run(["taskkill","/PID",str(process.pid),"/T","/F"],capture_output=True)
            else:process.terminate()
    threading.Thread(target=finish,daemon=True).start()
    return dict(status="stopping")
dist=ROOT/"frontend/dist"
if dist.exists():
    app.mount("/assets",StaticFiles(directory=dist/"assets"),name="assets")
    @app.get("/{path:path}")
    def index(path:str):
        if path.startswith("api/"):raise HTTPException(404)
        return FileResponse(dist/"index.html")

@app.on_event("shutdown")
def shutdown_workers():
    for process in list(processes.values()):
        if process.poll() is None:
            if os.name=="nt":
                subprocess.run(["taskkill","/PID",str(process.pid),"/T","/F"],capture_output=True)
            else:
                process.terminate()



