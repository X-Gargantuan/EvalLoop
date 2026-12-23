import hashlib,json,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SOURCE=Path(os.environ.get("TAU_PLATFORM_RUNTIME_SOURCE",str(ROOT/"tau2")))
STORE=ROOT/"runs"
STORE.mkdir(exist_ok=True)
sys.path.insert(0,str(SOURCE/"src"))
from dotenv import load_dotenv
load_dotenv(ROOT/"tau2/.env")
# Initialize the upstream package before concurrent HTTP requests import its modules.
import tau2
import tau2.utils
def dump(path,value):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(value,ensure_ascii=False,default=str),encoding="utf-8")
    temp.replace(path)
def read(path,default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default
def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()
def tasks_for(domain,language,subset):
    from tau2.multilingual.runtime import load_language
    loaded=load_language(language,domain,mode="text")
    spec=read(SOURCE/"data/tau2/task_subsets"/(subset+".json"))
    if not spec or spec["domain"]!=domain: raise ValueError("题目集与业务域不匹配")
    ids=set(spec["task_ids"])
    return [(t,loaded.metadata[t.id].canonical_task_id) for t in loaded.tasks
            if loaded.metadata[t.id].canonical_task_id in ids]

def task_subset_catalog(language):
    """Count the intersection with the selected language, not the source frame."""
    from tau2.multilingual.runtime import load_language
    populations={}
    subsets=[]
    for path in sorted((SOURCE/"data/tau2/task_subsets").glob("*.json")):
        spec=read(path)
        domain=spec["domain"]
        original_count=len(spec["task_ids"])
        row=dict(name=path.stem,domain=domain,original_count=original_count,
                 count=0,language=language,error=None)
        if domain not in ("retail","airline","telecom"):
            row["error"]="该业务域尚未适配"
        else:
            if domain not in populations:
                try:
                    loaded=load_language(language,domain,mode="text")
                    populations[domain]=({loaded.metadata[t.id].canonical_task_id
                                          for t in loaded.tasks},None)
                except Exception as exc:
                    populations[domain]=(set(),str(exc))
            ids,error=populations[domain]
            row["error"]=error
            row["count"]=len(ids.intersection(spec["task_ids"]))
        subsets.append(row)
    return subsets
