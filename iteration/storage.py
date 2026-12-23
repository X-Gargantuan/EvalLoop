import os, json, hashlib, uuid, re, shutil, time, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("ITERATION_HOME", ROOT / "iteration/local"))
PACK = HOME / "sources"
JOBS = HOME / "jobs"
for d in PACK, JOBS:
    d.mkdir(parents=True, exist_ok=True)


def req(b, m):
    if not b:
        raise ValueError(m)


def safe(x):
    req(isinstance(x, str) and re.fullmatch("[a-zA-Z0-9_-]{1,140}", x), "无效编号")
    return x


def read(p):
    return json.loads(p.read_text(encoding="utf8"))


def write(p, v):
    p.parent.mkdir(exist_ok=True, parents=True)
    q = p.with_suffix(".tmp")
    q.write_text(json.dumps(v, ensure_ascii=False, default=str), encoding="utf8")
    os.replace(q, p)


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def seal(p):
    return {
        str(f.relative_to(p)): digest(f)
        for f in p.rglob("*")
        if f.is_file() and "__pycache__" not in f.parts and f.name != "seal.json"
    }


def catalog():
    found = {}
    for root in (ROOT,):
        for r in (root / "runs").glob("*"):
            if (
                not re.fullmatch("[a-f0-9]{32}", r.name)
                or not (r / "finished.json").exists()
            ):
                continue
            if not (r / "tasks.json").exists():
                continue
            cfg = read(r / "config.json")
            if cfg.get("domain") != "retail":
                continue
            found.setdefault(r.name, r)
    return found


def copytree(src, dst):
    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns(
            "__pycache__", ".env*", "*.pyc", ".git", "results"
        ),
    )


def ingest(id):
    r = catalog()[safe(id)]
    dest = PACK / id
    if dest.exists():
        return read(dest / "manifest.json")
    p = PACK / ("." + uuid.uuid4().hex)
    p.mkdir()
    cfg = read(r / "config.json")
    agent=read(r/"agent_version/version.json") if (r/"agent_version/version.json").exists() else {}
    req(agent.get("domain",cfg["domain"])==cfg["domain"] and agent.get("ref")==cfg.get("agent_ref"),"客服与实验领域不一致")
    tasks = read(r / "tasks.json")
    exact = all(
        (r / k).exists()
        for k in [
            "runtime",
            "runtime.json",
            "agent_version",
            "versions",
            "versions.json",
        ]
    )
    base = p / "base"
    base.mkdir()
    for k in [
        "framework.json",
        "config.json",
        "source.json",
        "runtime.json",
        "versions.json",
        "retest_sources.json",
        "retest_context.json",
        "tasks.json",
    ]:
        if (r / k).exists():
            shutil.copy2(r / k, base / k)
    for k in ["agent_version", "versions", "runtime"]:
        if (r / k).exists():
            copytree(r / k, base / k)
    if not (base / "runtime").exists():
        for sub in ["src/tau2", "data/tau2"]:
            copytree(ROOT / "tau2" / sub, base / "runtime" / sub)
    good = []
    bad = []
    unknown = []
    failed = set()
    for t in tasks:
        tid = safe(t["id"])
        scores = []
        dur = 0
        for i in range(cfg["trials"]):
            key = f"{tid}__{i}"
            f = r / (key + ".result.json")
            if not f.exists():
                scores.append(None)
                continue
            res = read(f)
            score = (res.get("reward_info") or {}).get("reward")
            scores.append(score)
            dur += res.get("duration") or 0
            if score == 0:
                failed.add(key)
                for path in r.glob(key + ".*.json"):
                    shutil.copy2(path, p / path.name)
        row = dict(
            id=tid,
            summary=t["task"]["user_scenario"]["instructions"]["reason_for_call"],
            scores=scores,
            seconds=round(dur, 1),
        )
        (
            bad
            if 0 in scores
            else good if scores and all(x == 1 for x in scores) else unknown
        ).append(row)
    if (r / "events.jsonl").exists():
        with (r / "events.jsonl").open(encoding="utf8") as stream:
            for line in stream:
                k = json.loads(line).get("trial")
                if k in failed:
                    with (p / (k + ".jsonl")).open("a", encoding="utf8") as out:
                        out.write(line)
    meta = dict(
        id=id,
        name=cfg["name"],
        good=good,
        bad=bad,
        unknown=unknown,
        exact=exact,
        config={k: v for k, v in cfg.items() if k not in ["task_ids", "model_pricing"]},
        created=time.time(),
    )
    write(p / "manifest.json", meta)
    write(p / "seal.json", seal(p))
    p.rename(dest)
    return meta


def source(j):
    return PACK / safe(j["source"])


def jobfile(j):
    return JOBS / safe(j["id"]) / "job.json"


def save(j):
    write(jobfile(j), j)


def load(id):
    return read(JOBS / safe(id) / "job.json")


def task(j, tid):
    return next(t for t in read(source(j) / "base/tasks.json") if t["id"] == tid)


def create(d):
    p = PACK / safe(d["source"])
    m = read(p / "manifest.json")
    req(m["exact"] or d.get("legacy"), "历史代码缺失，须确认重建")
    req(d["name"].strip() and m["bad"], "需要名称和失败任务")
    ids = list(dict.fromkeys(d["selected"]))
    req(
        ids and set(ids) <= {r["id"] for r in m["good"]},
        "完整集仅能选择原实验全部试验通过的题目",
    )
    req(d["repeat"] in [1, 3, 5] and 1 <= d["limit"] <= 10, "检查轮次")
    req(re.fullmatch(r"deepseek/[\w.-]+", d["model"]), "请选择 DeepSeek 模型")
    j = dict(
        id=uuid.uuid4().hex[:12],
        source=m["id"],
        domain=m["config"]["domain"],
        agent_ref=m["config"].get("agent_ref") or m["config"]["domain"]+"/"+m["config"].get("agent_version","builtin-v1").replace("builtin-v1","agent-v1.0.0"),
        baseline=(m.get("config",{}).get("agent_version") or "builtin-v1").replace("builtin-v1","agent-v1.0.0"),
        created=time.time(),
        name=d["name"],
        selected=ids,
        exact=m["exact"],
        repeat=d["repeat"],
        limit=d["limit"],
        model=d["model"],
        reg=[],
        cases={
            r["id"]: dict(
                domain="待归因", reason="", group="", category="", status="待归因"
            )
            for r in m["bad"]
        },
        history=[],
        current="",
        state="待归因",
        log=[],
        usage=[],
    )
    save(j)
    return j


