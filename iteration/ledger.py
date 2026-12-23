"""Local, transactionally checkpointed iteration jobs. The source store is read-only."""

from collections import defaultdict
import sqlite3, contextlib, json, os, re, time, uuid, hashlib, shutil
from pathlib import Path
from storage import HOME, ROOT, PACK, JOBS, read, write, safe, req, seal, copytree

DB = HOME / "iteration.sqlite"
ROLES = ("diagnosis", "clustering", "repair", "review", "verification")
OWNERS = ("客服", "模拟用户", "题目", "评分", "待确认")
AUTO = OWNERS[:2]


def encode(v):
    return json.dumps(v, ensure_ascii=False, sort_keys=True, default=str)


def sha(v):
    return hashlib.sha256(encode(v).encode()).hexdigest()


@contextlib.contextmanager
def db():
    c = sqlite3.connect(DB, timeout=15)
    try:
        c.execute("pragma journal_mode=WAL")
        c.executescript(
            """CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,rev INTEGER,body TEXT,updated REAL);
        CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT,job TEXT,at REAL,msg TEXT);
        CREATE INDEX IF NOT EXISTS event_job ON events(job,seq);
        CREATE TABLE IF NOT EXISTS commands(key TEXT PRIMARY KEY,job TEXT);
        CREATE TABLE IF NOT EXISTS suites(scope TEXT,version TEXT,body TEXT,PRIMARY KEY(scope,version));"""
        )
        with c:
            yield c
    finally:
        c.close()


class Conflict(Exception):
    pass


def fetch(id):
    with db() as c:
        row = c.execute("select body from jobs where id=?", (safe(id),)).fetchone()
        req(row, "未找到作业")
        j = json.loads(row[0])
        req(not j.get("deleted_at"), "实验已删除")
        return j


def listing():
    with db() as c:
        return [
            summary(j)
            for row in c.execute("select body from jobs order by updated desc")
            if not (j := json.loads(row[0])).get("deleted_at")
        ]


def summary(j):
    out = {
        k: j[k]
        for k in ("id", "name", "source", "domain", "created", "state", "active", "rev")
    }
    out.update(
        stage=j.get("stage", "legacy"),
        analysis_id=j.get("analysis_id"),
        reusable=can_reuse(j),
        batches_count=len(j.get("batch_plan", [])),
        task_edits=sum(
            len(h["patch"])
            for h in j["history"]
            if h["owner"] == "题目" and isinstance(h["patch"], dict)
        ),
        total=len(j["cases"]),
        resolved=sum(t["status"] == "已解决" for t in j["cases"].values()),
        issues=len(j["issues"]),
    )
    return out


def log_since(id, seq):
    with db() as c:
        return c.execute(
            "select seq,at,msg from events where job=? and seq>? order by seq limit 300",
            (id, seq),
        ).fetchall()


def commit(j, msg, cmd=None, publish=False):
    old = j["rev"]
    j["updated"] = time.time()
    j["rev"] = old + 1
    with db() as c:
        c.execute("begin immediate")
        if cmd:
            c.execute("insert into commands values(?,?)", (cmd, j["id"]))
        if not old:
            c.execute(
                "insert into jobs values(?,?,?,?)",
                (j["id"], 1, encode(j), j["updated"]),
            )
        elif not c.execute(
            "update jobs set rev=?,body=?,updated=? where id=? and rev=?",
            (j["rev"], encode(j), j["updated"], j["id"], old),
        ).rowcount:
            raise Conflict("作业已变化，请刷新")
        if publish:
            c.execute(
                "insert or replace into suites values(?,?,?)",
                (j["scope"], sha(j["active"]), encode(j["reg"])),
            )
        if msg:
            c.execute(
                "insert into events(job,at,msg) values(?,?,?)",
                (j["id"], j["updated"], msg),
            )


def root(j):
    return JOBS / safe(j["id"])


def src(j):
    return PACK / safe(j["source"])


def meta(s):
    return read(PACK / safe(s) / "manifest.json")


def sources():
    found = {}
    for r in (ROOT / "runs").glob("*"):
        if not re.fullmatch("[a-f0-9]{32}", r.name) or not all(
            (r / k).is_file() for k in ("tasks.json", "config.json", "finished.json")
        ):
            continue
        cfg = read(r / "config.json")
        if cfg["domain"] not in ("retail", "airline", "telecom"):
            continue
        sid = "s2_" + r.name
        ready = (PACK / sid / "manifest.json").exists()
        row = dict(
            id=sid,
            origin=r.name,
            name=cfg["name"],
            domain=cfg["domain"],
            language=cfg["language"],
            k=cfg["trials"],
            n=len(cfg["task_ids"]),
            ready=ready,
            at=(r / "finished.json").stat().st_mtime,
        )
        if ready:
            m = meta(sid)
            row.update(ok=len(m["good"]), bad=len(m["bad"]), exact=m["exact"])
        found[sid] = row
    return found


def slots(p, ids, k):
    out = {i: [None] * k for i in ids}
    for suffix in ("result", "error"):
        for f in p.glob("*." + suffix + ".json"):
            key = f.name.rsplit(".", 2)[0]
            r = read(f)
            tid = r.get("task_id")
            if tid not in out:
                continue
            i = int(key.rsplit("__", 1)[1])
            req(
                0 <= i < k and r.get("trial", i) == i and out[tid][i] is None,
                "试验槽位冲突 " + key,
            )
            reward = (
                (r.get("reward_info") or {}).get("reward")
                if suffix == "result"
                else None
            )
            out[tid][i] = dict(
                key=key,
                score=reward if reward in (1, 0) else None,
                kind=suffix,
                seconds=r.get("duration") or 0,
            )
    return out


def ingest(sid):
    req(sid in sources(), "仅支持本地已结束的三域实验")
    dest = PACK / sid
    if dest.exists():
        return meta(sid)
    r = ROOT / "runs" / sid[3:]
    req(
        not r.is_symlink()
        and all(
            not f.is_symlink() and not getattr(f, "is_junction", lambda: False)()
            for f in r.rglob("*")
        ),
        "来源包含链接，拒绝导入",
    )
    temp = PACK / ("." + uuid.uuid4().hex)
    base = temp / "base"
    base.mkdir(parents=True)
    try:
        cfg = read(r / "config.json")
        tasks = read(r / "tasks.json")
        ids = [t["id"] for t in tasks]
        req(
            len(set(ids)) == len(ids) and set(ids) == set(cfg["task_ids"]),
            "题目清单不一致",
        )
        for file in (
            "config",
            "runtime",
            "versions",
            "framework",
            "tasks",
            "retest_sources",
            "retest_context",
            "source",
        ):
            if (r / (file + ".json")).exists():
                shutil.copy2(r / (file + ".json"), base)
        for name in ("runtime", "agent_version", "versions"):
            if (r / name).exists():
                copytree(r / name, base / name)
        exact = all(
            (base / n).exists()
            for n in (
                "agent_version/version.json",
                "runtime",
                "runtime.json",
                "versions",
                "versions.json",
                "framework.json",
            )
        )
        if exact:
            av = read(base / "agent_version/version.json")
            req(
                av.get("domain", cfg["domain"]) == cfg["domain"]
                and av.get("ref") == cfg.get("agent_ref"),
                "客服版本与领域冲突",
            )
        m = dict(
            id=sid,
            name=cfg["name"],
            config={
                k: v for k, v in cfg.items() if k not in ("task_ids", "model_pricing")
            },
            exact=exact,
            bad=[],
            good=[],
            unknown=[],
            schema=2,
        )
        index = slots(r, ids, cfg["trials"])
        for t in tasks:
            tid = t["id"]
            values = index[tid]
            scores = [v and v["score"] for v in values]
            group = (
                "bad"
                if 0 in scores
                else "good" if all(x == 1 for x in scores) else "unknown"
            )
            ins = t["task"]["user_scenario"]["instructions"]
            m[group].append(
                dict(
                    id=tid,
                    summary=(
                        ins.get("reason_for_call", "")
                        if isinstance(ins, dict)
                        else str(ins)
                    ),
                    scores=scores,
                    slots=values,
                    seconds=round(sum(v["seconds"] for v in values if v), 1),
                )
            )
            target = temp / ("cases" if group == "bad" else "protected")
            target.mkdir(exist_ok=True)
            for v in filter(None, values):
                for suffix in ("result", "efficiency", "error"):
                    f = r / (v["key"] + "." + suffix + ".json")
                    if f.exists():
                        shutil.copy2(f, target)
        if (r / "events.jsonl").exists():
            allowed = {v["key"] for t in m["bad"] for v in t["slots"] if v}
            with (r / "events.jsonl").open(encoding="utf8") as stream:
                for line in stream:
                    entry = json.loads(line)
                    k = entry.get("trial")
                    if k in allowed:
                        with (temp / "cases" / (k + ".jsonl")).open(
                            "a", encoding="utf8"
                        ) as f:
                            f.write(line)

        write(temp / "manifest.json", m)
        write(temp / "seal.json", seal(temp))
        temp.rename(dest)
        return m
    finally:
        if temp.exists():
            shutil.rmtree(temp)


def config(d):
    opt = {}
    for key, default, lo, hi in [
        ("repeat", 3, 1, 10),
        ("regression", 3, 1, 10),
        ("holdout", 2, 1, 10),
        ("extra", 2, 0, 5),
        ("limit", 3, 1, 10),
        ("concurrency", 3, 1, 12),
        ("drop", 2, 0, 100),
        ("stableDrop", 5, 0, 100),
        ("calls", 300, 1, 10000),
        ("trials", 500, 1, 10000),
        ("minutes", 180, 1, 1440),
    ]:
        n = d.get(key, default)
        req(type(n) == int and lo <= n <= hi, "无效设置 " + key)
        opt[key] = n
    models = {
        k: d.get("models", {}).get(k, "deepseek/deepseek-flash")
        for k in (
            ("diagnosis", "clustering")
            if d.get("stage") == "analysis"
            else (
                ("repair", "audit", "report")
                if d.get("stage") == "repair"
                else (
                    ("diagnosis", "clustering", "repair", "report")
                    if d.get("flow") == 4
                    else ROLES
                )
            )
        )
    }
    req(
        all(re.fullmatch(r"deepseek/[\w.-]+", x) for x in models.values()),
        "仅允许本机已配置的 DeepSeek 连接",
    )
    if d.get("flow") == 4:
        rate = d.get("minFullPercent", 95)
        req(
            type(rate) == int and 1 <= rate <= 100,
            "完整集最低通过率须为 1 到 100 的整数",
        )
        opt["minFullPercent"] = rate
        for k in ("extra", "drop", "stableDrop", "holdout"):
            opt.pop(k)
    return dict(opt, models=models)


def case_results(j):
    for row in meta(j["source"])["bad"]:
        if row["id"] in j["cases"]:
            for slot in row["slots"]:
                if slot and slot["kind"] == "result":
                    yield src(j) / "cases" / (slot["key"] + ".result.json")


def new(d):
    m = meta(d["source"])
    cfg = m["config"]
    req(
        isinstance(d.get("selected"), list)
        and (d["selected"] or d.get("stage") == "analysis")
        and all(isinstance(k, str) for k in d["selected"]),
        "完整评测集至少选择一道题",
    )
    selected = list(dict.fromkeys(d["selected"]))
    req(d["name"].strip() and m["bad"], "请输入名称且来源需有有效失败")
    req(set(selected) <= {r["id"] for r in m["good"]}, "只能勾选同一来源全部通过的题目")
    ids = d.get("badcase_ids")
    req(
        isinstance(ids, list) and ids and all(isinstance(k, str) for k in ids),
        "请至少选择一道失败任务",
    )
    chosen = set(ids)
    bad = {x["id"] for x in m["bad"]}
    req(chosen <= bad, "只能选择来源实验中的失败任务")
    version = {
        k: cfg.get(k + "_version", "builtin-v1").replace(
            "builtin-v1", prefix + "-v1.0.0"
        )
        for k, prefix in [
            ("agent", "agent"),
            ("framework", "framework"),
            ("tasks", "dataset"),
        ]
    }
    scope = sha(
        [
            cfg["domain"],
            cfg["language"],
            cfg.get("version_fingerprints"),
            cfg.get("agent_version_fingerprint"),
        ]
    )
    with db() as c:
        reg = {}
        for (val,) in c.execute("select body from suites where scope=?", (scope,)):
            reg.update(json.loads(val))
    reg = {k: v for k, v in reg.items() if v["tid"] not in bad - chosen}
    if d.get("stage") == "analysis":
        reg = {}
    known = {r["id"] for name in ("bad", "good", "unknown") for r in m[name]}
    req(
        not set(selected) & {i["tid"] for i in reg.values()}, "历史回归题不能作为保护题"
    )
    j = dict(
        id=uuid.uuid4().hex[:12],
        source=m["id"],
        name=d["name"].strip()[:100],
        created=time.time(),
        rev=0,
        scope=scope,
        domain=cfg["domain"],
        language=cfg["language"],
        state="待归因",
        exact=m["exact"],
        selected=selected,
        options=config(d),
        baseline=version.copy(),
        source_bad_count=len(bad),
        badcase_ids=[x["id"] for x in m["bad"] if x["id"] in chosen],
        active=version,
        delta={"客服": "", "模拟用户": ""},
        history=[],
        reg=reg,
        missing_reg=[i["tid"] for i in reg.values() if i["tid"] not in known],
        issues={},
        cases={
            x["id"]: dict(scores=x["scores"], status="待归因")
            for x in m["bad"]
            if x["id"] in chosen
        },
        usage=[],
        spent=0,
        elapsed=0,
        epoch=0,
        events=[],
        calls=0,
    )
    root(j).mkdir(parents=True)
    j["seed_base"] = 10000 + int(j["id"][:6], 16)
    write(root(j) / "plan.json", j)
    return j


def findings(j):
    """Reconstruct both collections from immutable trials, including legacy v4 jobs."""
    result = {"roots": [], "suite": []}
    last = {tuple(h["issues"]): h["id"] for h in j["history"]}
    for h in j["history"]:
        reason = h.get("new_root")
        if not reason and last[tuple(h["issues"])] == h["id"]:
            reason = next(
                (
                    j["issues"][k]["handoff"]
                    for k in h["issues"]
                    if j["issues"][k].get("handoff", "").startswith("新根因 · ")
                ),
                None,
            )
        for key, stage in (("roots", "单点"), ("suite", "完整集")):
            if key == "roots" and not reason:
                continue
            g = h["gates"].get(stage, {})
            rows = defaultdict(list)
            for row in g.get("rows", []):
                v = row["candidate"]
                rows[v["tid"]].append(v)
            for tid, vs in rows.items():
                if not any(v["score"] == 0 for v in vs):
                    continue
                result[key].append(
                    dict(
                        tid=tid,
                        version=h["id"],
                        group=h["group"],
                        state=h["state"],
                        versions=h["version"],
                        trials=vs,
                        reason=(
                            reason if key == "roots" else g.get("note") or g["state"]
                        ),
                    )
                )
    return result


def can_reuse(j):
    return bool(
        j.get("flow") == 4
        and j.get("stage") != "repair"
        and j["state"] in ("完成", "带待办完成")
        and j.get("queued")
        and j.get("batch_plan")
        and all(x["status"] != "误报已关闭" for x in j["issues"].values())
    )


def split_job(d):
    stage = d["stage"]
    req(stage in ("analysis", "repair"), "实验类型无效")
    if stage == "analysis":
        j = new(dict(d, selected=[], flow=4))
    else:
        a = fetch(d["analysis_id"])
        req(can_reuse(a), "请选择已完成且有自动修复批次的分析实验")
        j = new(dict(d, source=a["source"], badcase_ids=list(a["cases"]), flow=4))
        req(j["baseline"] == a["baseline"], "原始版本不一致")
        plan = a["batch_plan"]
        targets = {k for ids in plan for k in ids}
        issues = {}
        for k, x in a["issues"].items():
            y = {
                key: v
                for key, v in x.items()
                if key not in ("version", "handoff", "status", "skipped", "resolution")
            }
            y["status"] = "待修复" if k in targets else "待人工"
            if k not in targets:
                y["handoff"] = x.get("handoff") or x["why"]
            issues[k] = y
            j["cases"][x["tid"]].update(
                count=1, done=0, status="待修复" if k in targets else "已上报人工"
            )
        j.update(
            analysis_id=a["id"],
            analysis_hash=sha([issues, plan]),
            issues=issues,
            batch_plan=plan,
            queued=True,
            state="待修复",
        )
    j.update(flow=4, stage=stage)
    write(root(j) / "plan.json", j)
    return j
