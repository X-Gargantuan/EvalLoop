from release_names import allocate,folder,note
"""Scoped releases for simulator, environment, tasks and evaluation standards."""
import hashlib
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from common import ROOT,SOURCE,digest,dump,read

COMPONENTS=ROOT/'components'
KINDS=('user','environment','tasks','standard')
FIELDS={kind:kind+'_version' for kind in KINDS}
_lock=threading.RLock()

def _scope(kind,domain,language):
    if kind not in KINDS or domain not in ('retail','airline','telecom') or not re.fullmatch(r'[a-z][a-z0-9-]{0,19}',language):
        raise ValueError('无效的版本类型或业务范围')
    return COMPONENTS/kind/domain/language

def _copy(source,target):
    shutil.copytree(source,target,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc','.git'))

def _files(path):
    result={}
    for item in sorted(path.rglob('*')):
        if '__pycache__' in item.parts:continue
        if item.is_symlink():raise ValueError('版本不支持符号链接')
        if item.is_file() and item!=path/'version.json':
            content=item.read_bytes()
            if item.suffix=='.py':
                try:compile(content,str(item),'exec')
                except SyntaxError as exc:raise ValueError(str(exc)) from exc
            result[item.relative_to(path).as_posix()]=hashlib.sha256(content).hexdigest()
    return result

def task_relative_path(ident):
    token=quote(ident,safe='')
    if len(token)>60:token=token[:36]+'_'+hashlib.sha256(ident.encode()).hexdigest()[:20]
    return 'tasks/task_'+token+'.json'

def read_task_rows(directory):
    """One version owns its complete population; the index fixes order and IDs."""
    index=read(directory/'tasks.index.json')
    if index is None:return read(directory/'tasks.json',[]) # Historical layout, read only.
    if not isinstance(index,list):raise ValueError('题目索引必须是数组')
    rows=[];seen=set()
    for item in index:
        ident=item['id'];relative=task_relative_path(ident)
        if ident in seen or item.get('file')!=relative:raise ValueError('题目索引包含重复 ID 或无效文件路径')
        seen.add(ident);row=read(directory/relative)
        if not row or row.get('id')!=ident or row.get('task',{}).get('id')!=ident:raise ValueError('题目文件缺失或 ID 不匹配：'+ident)
        rows.append({**row,'fingerprint':digest(row['task'])})
    return rows

def write_task_rows(directory,rows):
    (directory/'tasks').mkdir(exist_ok=True)
    index=[]
    for row in rows:
        relative=task_relative_path(row['id'])
        dump(directory/relative,{**row,'fingerprint':digest(row['task'])})
        index.append(dict(id=row['id'],file=relative))
    dump(directory/'tasks.index.json',index)
    # A resumed migration can leave earlier long filenames. Remove only obsolete
    # copies whose task ID and full payload are present in the new population.
    expected={row['id']:row['task'] for row in rows};kept={item['file'] for item in index}
    for path in (directory/'tasks').glob('task_*.json'):
        if path.relative_to(directory).as_posix() in kept:continue
        previous=read(path,{})
        if previous.get('id') in expected and previous.get('task')==expected[previous['id']]:path.unlink()
    legacy=directory/'tasks.json'
    if legacy.is_file():legacy.unlink() # Exact obsolete aggregate; run snapshots are never migrated.

def _check_complete(directory,manifest):
    kind=manifest['kind']
    required=list(manifest.get('required_files',[]))
    if kind=='tasks':
        required+=['subsets.json','tasks.index.json' if (directory/'tasks.index.json').exists() else 'tasks.json']
    elif kind=='standard':
        required+=['settings.json',*['code/tau2/evaluator/'+name for name in
                    ('evaluator.py','evaluator_env.py','evaluator_nl_assertions.py','evaluator_base.py','evaluator_action.py','evaluator_communicate.py')]]
    elif kind=='user':required+=['settings.json','code/tau2/user/user_simulator.py']
    else:required+=['database.json','code/tau2/environment/environment.py','code/tau2/domains/'+manifest['domain']+'/environment.py']
    missing=[name for name in required if not (directory/name).is_file()]
    if missing:raise ValueError('版本内容不完整，缺少：'+', '.join(missing[:8]))
    if kind=='tasks':
        rows=read_task_rows(directory)
        if not rows:raise ValueError('题目版本不能为空')
        if not isinstance(read(directory/'subsets.json'),dict):raise ValueError('题目集定义必须是对象')

def seal(directory):
    manifest=read(directory/'version.json')
    _check_complete(directory,manifest)
    manifest.update(layout_version=2,required_files=sorted(_files(directory)))
    manifest.pop('fingerprint',None)
    dump(directory/'version.json',manifest)

def migrate_component_versions():
    """Upgrade live releases once, preserving run snapshots and parent contents."""
    upgraded=[]
    if not COMPONENTS.exists():return upgraded
    for path in COMPONENTS.glob('*/*/*/*/version.json'):
        manifest=read(path)
        if manifest.get('layout_version')==2:continue
        directory=path.parent
        _check_complete(directory,manifest)
        if manifest['kind']=='tasks':write_task_rows(directory,read_task_rows(directory))
        seal(directory);upgraded.append(str(directory))
    return upgraded

def describe(path):
    manifest=read(path/'version.json')
    if not manifest:raise ValueError('版本清单不存在')
    _check_complete(path,manifest)
    manifest={k:v for k,v in manifest.items() if k!='fingerprint'}
    return dict(**manifest,fingerprint=digest([manifest,_files(path)]))

def ensure_builtin(kind,domain,language):
    directory=_scope(kind,domain,language)/folder(kind,'builtin-v1')
    with _lock:
        if (directory/'version.json').is_file():return directory
        directory.mkdir(parents=True,exist_ok=True)
        if kind=='user':
            _copy(SOURCE/'src/tau2/user',directory/'code/tau2/user')
            dump(directory/'settings.json',dict(extra_guidelines=''))
        elif kind=='standard':
            _copy(SOURCE/'src/tau2/evaluator',directory/'code/tau2/evaluator')
            dump(directory/'settings.json',dict(evaluation_type='all',extra_judge_instructions=''))
        elif kind=='tasks':
            from tau2.multilingual.runtime import load_language
            loaded=load_language(language,domain,mode='text')
            write_task_rows(directory,[dict(id=t.id,canonical_id=loaded.metadata[t.id].canonical_task_id,
                 task=t.model_dump(mode='json'),fingerprint=digest(t.model_dump(mode='json'))) for t in loaded.tasks])
            dump(directory/'subsets.json',{p.stem:read(p)['task_ids'] for p in (SOURCE/'data/tau2/task_subsets').glob('*.json') if read(p)['domain']==domain})
        else:
            from tau2.multilingual.runtime import load_language,language_environment_kwargs
            loaded=load_language(language,domain,mode='text')
            kwargs=language_environment_kwargs(loaded)
            for package in ('environment','domains/'+domain):_copy(SOURCE/'src/tau2'/package,directory/'code/tau2'/package)
            for relative in ('domains/'+domain,'multilingual/'+language,'task_subsets','benchmarks'):
                _copy(SOURCE/'data/tau2'/relative,directory/'data/tau2'/relative)
            database=kwargs.get('db')
            if database is None:
                from tau2.registry import registry
                database=registry.get_env_constructor(domain)(**kwargs).tools.db
            dump(directory/'database.json',database.model_dump(mode='json'))
            if kwargs.get('user_db') is not None:dump(directory/'user_database.json',kwargs['user_db'].model_dump(mode='json'))
        names={'user':'默认模拟用户','environment':'原始评测环境','tasks':'原始题目','standard':'原始评测标准'}
        dump(directory/'version.json',dict(id='builtin-v1',kind=kind,domain=domain,language=language,
             name=names[kind]+' · v1',description='冻结自现有 τ 副本，未进行修复或策略修改。',created=0,parent_version=None))
        note(directory,'原始基线')
        seal(directory)
    return directory

def get_component(kind,domain,language,ident='builtin-v1',expected=None):
    if ident=='builtin-v1':ensure_builtin(kind,domain,language)

    directory=_scope(kind,domain,language)/folder(kind,ident)
    if directory.is_symlink() or not directory.is_dir():raise ValueError('所选版本不属于当前业务域或语言')
    value=describe(directory)
    if any(value[k]!=v for k,v in dict(id=ident,kind=kind,domain=domain,language=language).items()):raise ValueError('版本清单与范围不一致')
    if expected and expected!=value['fingerprint']:raise ValueError('版本在预检后发生变化，请重新预检')
    return value,directory

def list_components(kind,domain,language):
    ensure_builtin(kind,domain,language)
    values=[]
    for path in _scope(kind,domain,language).iterdir():
        if path.is_dir() and (path/"version.json").exists():
            try:values.append(dict(**get_component(kind,domain,language,read(path/"version.json")["id"])[0],available=True))
            except ValueError as exc:values.append(dict(id=path.name,name=path.name,available=False,error=str(exc)))
    return sorted(values,key=lambda r:(r['id']!='builtin-v1',-r.get('created',0)))

def content_file(kind):return {'user':'settings.json','standard':'settings.json','tasks':'tasks.json','environment':'database.json'}[kind]

def publish_component(kind,domain,language,base,name,description,content=None,expected=None,subsets=None,release_id=None,manual=""):
    if not name.strip():raise ValueError('版本名称不能为空')
    with _lock:
        parent,source=get_component(kind,domain,language,base,expected)
        if content is not None:
            if kind in ('user','standard') and not isinstance(content,dict):raise ValueError('配置必须是 JSON 对象')
            if kind=='user' and not isinstance(content.get('extra_guidelines',''),str):raise ValueError('extra_guidelines 必须是文本')
            if kind=='standard' and not isinstance(content.get('extra_judge_instructions',''),str):raise ValueError('裁判附加指令必须是文本')
            if kind=='tasks':
                from tau2.data_model.tasks import Task
                if not isinstance(content,list) or not content:raise ValueError('题目内容须为非空数组')
                base_rows={r['id']:r for r in read_task_rows(source)};rows=[]
                for row in content:
                    task=Task.model_validate(row.get('task',row));raw=task.model_dump(mode='json')
                    rows.append(dict(id=task.id,canonical_id=row.get('canonical_id',base_rows.get(task.id,{}).get('canonical_id',task.id)),task=raw,fingerprint=digest(raw)))
                if len({r['id'] for r in rows})!=len(rows):raise ValueError('题目 ID 不可重复')
                # A submitted question is a change to that question, not deletion
                # of every other member of this version.
                for row in rows:base_rows[row['id']]=row
                content=list(base_rows.values())
            elif kind=='standard':
                from tau2.evaluator.evaluator import EvaluationType
                EvaluationType(content.get('evaluation_type','all'))
            elif kind=='environment':
                # Use the baseline database schema for this scope.
                from tau2.multilingual.runtime import load_language,language_environment_kwargs
                from tau2.registry import registry
                env=registry.get_env_constructor(domain)(**language_environment_kwargs(load_language(language,domain,mode='text')))
                content=type(env.tools.db).model_validate(content).model_dump(mode='json')
            if kind in ('user','standard') and not isinstance(content,dict):raise ValueError('配置必须是 JSON 对象')
            if kind in ('user','standard'):content={**read(source/'settings.json',{}),**content}
        if subsets is not None:
            if kind!='tasks' or not isinstance(subsets,dict):raise ValueError('仅题目版本支持题目集对象')
            for key,ids in subsets.items():
                if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}',key) or key=='version_all':raise ValueError('无效的题目集名称')
                if not isinstance(ids,list) or not all(isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):raise ValueError('题目集须为不重复的原始题目 ID 数组')
                known={r['canonical_id'] for r in (content or read_task_rows(source))}
                known.update(i for values in read(source/'subsets.json',{}).values() for i in values)
                if set(ids)-known:raise ValueError('题目集引用了该版本未收录的题目')
        ident=release_id or allocate(kind,_scope(kind,domain,language),base,manual);target=_scope(kind,domain,language)/ident
        target.mkdir(exist_ok=False)
        _copy(source,target)
        if kind=='tasks':
            write_task_rows(target,content if content is not None else read_task_rows(source))
            if subsets is not None:dump(target/'subsets.json',{**read(source/'subsets.json'),**subsets})
        elif content is not None:dump(target/content_file(kind),content)
        dump(target/'version.json',dict(id=ident,kind=kind,domain=domain,language=language,name=name.strip(),description=description,
             parent_version=base,parent_fingerprint=parent['fingerprint'],created=time.time()))
        note(target,name,folder(kind,base),description)
        seal(target)
        return describe(target)

def task_rows(domain,language,version,subset):
    _,directory=get_component('tasks',domain,language,version)
    rows=read_task_rows(directory);draws=read(directory/'subsets.json')
    if subset=='version_all':return rows
    if subset not in draws:raise ValueError('所选题目版本没有这个题目集')
    ids=set(draws[subset]);return [r for r in rows if r['canonical_id'] in ids]

def version_task_catalog(domain,language,version):
    _,directory=get_component('tasks',domain,language,version)
    rows=read_task_rows(directory)
    result=[dict(name=name,domain=domain,language=language,original_count=len(members),
                 count=sum(r['canonical_id'] in set(members) for r in rows),error=None)
            for name,members in read(directory/'subsets.json').items()]
    result.append(dict(name='version_all',domain=domain,language=language,original_count=len(rows),count=len(rows),error=None))
    return result

def validate_components(config):
    return {kind:get_component(kind,config.domain,config.language,getattr(config,field),
            config.version_fingerprints.get(kind))[0] for kind,field in FIELDS.items()}

def snapshot_components(config,run):
    metadata={}
    for kind,field in FIELDS.items():
        value,directory=get_component(kind,config.domain,config.language,getattr(config,field),config.version_fingerprints.get(kind))
        target=run/'versions'/kind;_copy(directory,target)
        if describe(target)['fingerprint']!=value['fingerprint']:raise ValueError('版本在复制时变化，请重新预检')
        dump(target/'version.json',value);metadata[kind]=value
    dump(run/'versions.json',metadata)
    return metadata

def build_runtime(run,config):
    """Freeze shared Python runtime, then overlay independently selected releases."""
    runtime=run/'runtime';_copy(SOURCE/'src/tau2',runtime/'src/tau2')
    if (run/'agent_version/code').exists():_copy(run/'agent_version/code',runtime/'src')
    for kind in ('user','environment','standard'):
        directory=run/'versions'/kind
        _check_complete(directory,read(directory/'version.json'))
        if (directory/'code').exists():_copy(directory/'code',runtime/'src')
    environment=run/'versions/environment'
    _copy(environment/'data',runtime/'data')
    database=read(environment/'database.json');domain=config.domain;language=config.language
    from tau2.multilingual.runtime import load_pack
    binding=load_pack(language).binding(domain)
    pack_root=runtime/'data/tau2/multilingual'/language
    bundle=pack_root/binding.regional_bundle_file if binding.regional_bundle_file else None
    rows=read_task_rows(run/'versions/tasks');tasks=[row['task'] for row in rows]
    from tau2.data_model.tasks import Task
    def same_tasks(left,right):return [Task.model_validate(t).model_dump(mode='json') for t in left]==[Task.model_validate(t).model_dump(mode='json') for t in right]
    user_database=read(environment/'user_database.json')
    if bundle is not None and bundle.exists():
        value=read(bundle)
        updated={**value,'database':database,'tasks':tasks}
        if same_tasks(value['tasks'],tasks):updated['tasks']=value['tasks']
        updated['metadata']={row['id']:value.get('metadata',{}).get(row['id'],{'canonical_task_id':row['canonical_id']}) for row in rows}
        if user_database is not None:updated['user_database']=user_database
        if value!=updated:dump(bundle,updated)
    else:
        path=runtime/'data/tau2/domains'/domain/'db.json'
        if path.exists():
            if read(path)!=database:dump(path,database)
        else:
            from tau2.utils import load_file,dump_file
            path=path.with_suffix('.toml')
            if load_file(path)!=database:dump_file(path,database)
            user_path=path.with_name('user_db.toml')
            if user_database is not None and load_file(user_path)!=user_database:dump_file(user_path,user_database)
    # File-published language bindings reject edited tasks unless their published
    # population also contains the selected release. Only modify this run's copy.
    if binding.tasks_file:
        path=pack_root/binding.tasks_file
        if not same_tasks(read(path),tasks):dump(path,tasks)
        if binding.task_metadata_file:
            meta=pack_root/binding.task_metadata_file;existing=read(meta,{})
            metadata={row['id']:existing.get(row['id'],{'canonical_task_id':row['canonical_id']}) for row in rows}
            if existing!=metadata:dump(meta,metadata)
    # Keep the exact shared/runtime bytes available for reproducible diagnostics.
    fingerprint=digest(_files(runtime))
    dump(run/'runtime.json',dict(fingerprint=fingerprint,source=str(runtime)))
    return runtime

def verify_snapshots(run):
    for kind,expected in read(run/'versions.json',{}).items():
        if describe(run/'versions'/kind)['fingerprint']!=expected['fingerprint']:raise ValueError('执行组件快照校验失败：'+kind)
