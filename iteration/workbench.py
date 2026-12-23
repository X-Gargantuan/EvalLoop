"""Iteration-only API, mounted under /api/iteration."""

from validation import *
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse, PlainTextResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.concurrency import run_in_threadpool
import threading, asyncio
from graphlib import TopologicalSorter

app = FastAPI()
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
)
lock = threading.RLock()
workers = {}


def busy(id):
    return id in workers and workers[id].poll() is None


@app.get("/api")
def catalog():
    legacy = [
        dict(id=p.parent.name, name=read(p).get("name", p.parent.name))
        for p in JOBS.glob("*/job.json")
    ]
    return dict(
        sources=sorted(sources().values(), key=lambda x: -x["at"]),
        jobs=[dict(row, busy=busy(row["id"])) for row in listing()],
        legacy=legacy,
    )


@app.get("/legacy/{id}")
def legacy(id: str):
    return read(JOBS / safe(id) / "job.json")


@app.get("/source/{sid}")
def source_info(sid: str):
    m = meta(sid)
    cfg = m["config"]
    scope = sha(
        [
            cfg["domain"],
            cfg["language"],
            cfg.get("version_fingerprints"),
            cfg.get("agent_version_fingerprint"),
        ]
    )
    with db() as c:
        m["excluded"] = list(
            {
                x["tid"]
                for r, in c.execute("select body from suites where scope=?", (scope,))
                for x in json.loads(r).values()
            }
        )
    return m


@app.get("/source/{sid}/task")
def task_info(sid: str, tid: str):
    return next(
        (t for t in read(PACK / safe(sid) / "base/tasks.json") if t["id"] == tid), None
    )


@app.get("/jobs/{id}")
def detail(id: str):
    j = fetch(id)
    if j.get("flow") == 4:
        j["findings"] = findings(j)
    j["busy"] = busy(id)
    j["events"] = log_since(id, max(0, last_seq(id) - 300))
    j["batches"] = groups(j)
    return j


def last_seq(id):
    with db() as c:
        return c.execute(
            "select coalesce(max(seq),0) from events where job=?", (id,)
        ).fetchone()[0]


@app.get("/jobs/{id}/events")
async def stream(id: str, request: Request):
    async def send():
        seq = int(request.headers.get("last-event-id", "0"))
        while not await request.is_disconnected():
            for row in log_since(id, seq):
                seq = row[0]
                yield f"id: {seq}\ndata: {encode(row)}\n\n"
            if not busy(id):
                yield "event: closed\ndata: done\n\n"
                break
            await asyncio.sleep(1)

    return StreamingResponse(send(), media_type="text/event-stream")


@app.get("/jobs/{id}/case")
def case(id: str, tid: str):
    return evidence(fetch(id), tid)


@app.get("/jobs/{id}/context")
def model_context(id: str, tid: str, trial: int):
    return requests_for(fetch(id), tid, trial)


@app.get("/jobs/{id}/trial")
def trial(id: str, run: str, key: str):
    p = root(fetch(id)) / safe(run)
    req(re.fullmatch("v[a-f0-9]{18}", run), "非验证运行")
    return dict(
        trace=load_trace(fetch(id), dict(run=run, key=key)),
        efficiency=read(p / (safe(key) + ".efficiency.json")),
    )


@app.get("/jobs/{id}/findings/{kind}")
def export_findings(id: str, kind: str):
    j = fetch(id)
    if kind not in ("roots", "suite") or j.get("flow") != 4:
        raise HTTPException(404)
    rows = findings(j)[kind]
    tasks = {r["id"]: r["task"] for r in read(src(j) / "base/tasks.json")}
    versions = {h["id"]: h for h in j["history"]}
    for row in rows:
        h = versions[row["version"]]
        row["task"] = h["delta"].get("tasks", {}).get(row["tid"], tasks[row["tid"]])
        for v in row["trials"]:
            v["trace"] = load_trace(j, v)
    return dict(
        job=id,
        source=j["source"],
        baseline=j["baseline"],
        kind=kind,
        items=rows,
        deltas={r["version"]: versions[r["version"]]["delta"] for r in rows},
    )


def report(j):
    resolved = sum(x["status"] == "已解决" for x in j["cases"].values())
    done = sum(x["status"] in ("已修复", "关联修复") for x in j["issues"].values())
    m = meta(j["source"])
    lines = [
        "# EvalLoop · " + j["name"],
        "",
        "## 实验范围",
        f"来源 {j['source'][3:]} · {j['domain']} / {j['language']} · 每题 {m['config']['trials']} 次",
        "初始 " + encode(j["baseline"]),
        "当前 " + encode(j["active"]),
        f"迭代实验 {j['id']}，本轮选择 {len(j['cases'])}/{len(m['bad'])} 道失败任务，题号 {', '.join(j['cases'])}。",
        f"稳定通过 {len(m['good'])} 题，选作完整评测集 {len(j['selected'])} 题。仅统计实际验证范围，未执行最终全库复验。",
        f"整题解决 {resolved}/{len(j['cases'])}，专项修复 {done}/{len(j['issues'])}。模拟用户修改独立计入框架。",
        f"智能体请求 {j['calls']}，已登记 Token {sum(x['tokens'] or 0 for x in j['usage'])}，验证试验预留 {j['spent']}。未登记费用未知。",
        "",
        "已搁置 "
        + str(sum(x["status"] == "已搁置" for x in j["issues"].values()))
        + " 个问题，未计入修复或正式回归。",
        "## 问题与交接",
    ]
    for x in j["issues"].values():
        lines.extend(
            [
                f"### 题 {x['tid']} · {x['id']} · {x['status']}",
                " / ".join([x["owner"], x["category"], x["group"]]),
                x["reason"],
                "证据 " + encode(x["evidence"]),
                (
                    "建议 " + x.get("suggestion", "")
                    if j.get("flow") == 4
                    else "验收 " + encode(x["card"])
                ),
                x.get("handoff", ""),
            ]
        )
    if j.get("flow") == 4:
        lines += [
            "## 实验总结",
            j.get("summary_md", "尚未汇总"),
            *j.get("reports", {}).values(),
        ]
    lines += ["## 版本与验证"]
    for h in j["history"]:
        lines.extend(
            [
                f"### {h['id']} · {h['group']} · {h['state']}",
                "父版 " + encode(h["parent"]),
                h["reason"],
                encode(h["patch"]),
                str(h.get("feedback", "")),
            ]
        )
        for k, g in h["gates"].items():
            lines.append(f"- {k} {g['state']} {encode(g.get('metrics',{}))}")
    lines += ["## 运行记录"] + [
        f"- {m}" for _, _, m in log_since(j["id"], max(0, last_seq(j["id"]) - 300))
    ]
    if j.get("flow") == 4:
        for key, rows in findings(j).items():
            lines.append(
                "## "
                + ("新根因 Badcase" if key == "roots" else "完整评测集问题集（待分析）")
            )
            lines.extend(
                f"- #{r['tid']} · {r['version']} · {r['state']} · {r['reason']}"
                for r in rows
            )
            if not rows:
                lines.append("暂无")
    if j.get("stage") == "analysis":
        lines = [
            "# " + j["name"],
            "归因与聚类 · " + j["state"],
            "自动批次 " + str(len(j.get("batch_plan", []))),
            *lines[lines.index("## 问题与交接") :],
        ]
    if j.get("stage") == "repair":
        lines += ["## 独立审查 · 来源分析 " + j["analysis_id"]]
        for h in j["history"]:
            lines.extend([h["id"] + " · " + h["state"], encode(h.get("reviews", {}))])
    return "\n\n".join(lines)


@app.get("/jobs/{id}/report")
def output(id: str):
    j = fetch(id)
    text = report(j)
    return PlainTextResponse(text)


def save_report(j):
    (root(j) / "report.md").write_text(report(j), encoding="utf8")
    write(root(j) / "report.json", j)


def publish(j):
    import customer_releases as cr, frameworks as fw

    cfg = meta(j["source"])["config"]
    domain, lang = j["domain"], j["language"]
    av = cr.get_version(
        cfg["agent_version"], cfg["agent_version_fingerprint"], domain=domain
    )
    parent = read(src(j) / "base/framework.json")
    req(
        parent["fingerprint"] == fw.resolve(domain, lang, parent["id"])["fingerprint"],
        "原始框架指纹变化",
    )
    req(
        not j.get("published")
        and any(j["delta"].values())
        and j["state"] in ("完成", "带待办完成"),
        "仅可发布已完成实验中的采纳版本一次",
    )
    req(not j["delta"].get("tools"), "仅允许发布提示词改动")
    result = {}
    if j["delta"]["模拟用户"]:
        extra = read(src(j) / "base/versions/user/settings.json").get(
            "extra_guidelines", ""
        )
        release = fw.Release(
            name=j["name"][:80],
            domain=domain,
            language=lang,
            parent=parent["id"],
            fingerprint=parent["fingerprint"],
            user={
                "extra_guidelines": (extra + "\n\n" + j["delta"]["模拟用户"]).strip()
            },
            standard={},
        )
        result["framework"] = fw.publish_release(release)["id"]
    if j["delta"]["客服"]:
        result["agent"] = cr.clone_version(
            cfg["agent_version"],
            j["name"],
            "迭代实验 " + j["id"],
            (av.get("instructions", "") + "\n" + j["delta"]["客服"]).strip(),
            cfg["agent_version_fingerprint"],
            domain=domain,
        )["id"]
    j["published"] = result
    pins = fw.resolve(domain, lang, result.get("framework", parent["id"]))["pins"]
    v = cr.get_version(result["agent"], domain=domain) if "agent" in result else av
    j["scope"] = sha(
        [domain, lang, {**cfg["version_fingerprints"], **pins}, v["fingerprint"]]
    )


def operation(d):
    with lock:
        action = d["action"]
        id = d.get("id")
        token = safe(d["token"])
        with db() as c:
            prior = c.execute(
                "select job from commands where key=?", (token,)
            ).fetchone()
            if prior:
                return dict(id=prior[0])
        if action == "import":
            return ingest(id)
        if action == "create":
            j = split_job(d)
            j["flow"] = 4
            commit(j, "冻结计划，尚未调用模型", token)
            save_report(j)
            return summary(j)
        j = fetch(id)
        if action not in ("pause", "cancel"):
            req(not busy(id), "请等待当前进程停止")
            if d.get("rev") != j["rev"]:
                raise Conflict("记录已变化，请刷新")
        if action == "delete":
            req(j["state"] not in ("分析中", "迭代中"), "请先暂停实验")
            j["deleted_at"] = time.time()
            commit(j, "删除迭代实验", token)
            return dict(id=id)
        if j.get("flow") in (3, 4):
            req(
                action in ("pause", "cancel", "analyze", "budget", "publish"),
                "自动模式无需手动分发或审批",
            )
            if action == "analyze":
                req(
                    j["state"] not in ("完成", "带待办完成") and not j["missing_reg"],
                    "实验已结束或历史回归数据缺失",
                )
            if action == "publish":
                req(j.get("stage") != "analysis", "分析实验不能发布")
                req(not j["delta"].get("tasks"), "含题目修订的组合版本仅保存在实验内")
        msg = action
        if action in ("pause", "cancel"):
            req(
                j["state"] not in ("评分暂停", "取消", "完成", "带待办完成"),
                "不可覆盖当前状态",
            )
            j["state"] = "暂停" if action == "pause" else "取消"
            j["elapsed"] += time.time() - j.pop("_start", time.time())
            msg = j["state"]
        elif action in ("skip", "restore"):
            x = j["issues"][d["key"]]
            req(x["owner"] != "评分", "评分器与评测标准问题不可跳过，必须人工复核")
            req(
                x["id"] not in j["reg"] and j["state"] != "取消",
                "不可变更已验收问题或取消的实验",
            )
            req(
                not j.get("dispute")
                or not any(
                    x["id"] in h["issues"] and h["state"] == "验证中"
                    for h in j["history"]
                ),
                "请先处理当前验证的评分争议",
            )
            if action == "skip":
                req(x["status"] in ("待人工", "待修复", "待分组"), "当前状态不可跳过")
                x["before_skip"] = x["status"]
                x.update(status="已搁置", skipped_at=time.time())
                for h in j["history"]:
                    if h["state"] == "验证中" and x["id"] in h["issues"]:
                        h.update(
                            state="范围变化已失效",
                            feedback="人工搁置部分问题，保留历史结果，剩余问题重新生成候选",
                        )
                msg = "跳过，暂时搁置 " + x["id"]
            else:
                req(x["status"] == "已搁置", "仅可恢复已搁置问题")
                x["status"] = x.pop("before_skip", "待人工")
                msg = "恢复问题 " + x["id"] + " · " + x["status"]
            update_cases(j)
            if j["state"] not in ("评分暂停", "预算暂停", "运行异常") and not any(
                c["status"] == "待归因" for c in j["cases"].values()
            ):
                j["state"] = "待确认分组" if groups(j) else "带待办完成"
        elif action == "recheck":
            req(
                j["state"] not in ("评分暂停", "取消") and not j["history"],
                "有候选后请另建实验",
            )
            tid = d["tid"]
            req(tid in j["cases"], "任务范围错误")
            affected = {k for k, x in j["issues"].items() if x["tid"] == tid}
            req(
                all(j["issues"][k]["status"] != "已搁置" for k in affected),
                "请先恢复该题已搁置的问题",
            )
            req(
                not any(set(x["depends"]) & affected for x in j["issues"].values()),
                "请先移除相关依赖",
            )
            j.setdefault("previous", []).extend(j["issues"].pop(k) for k in affected)
            j["cases"][tid] = dict(scores=j["cases"][tid]["scores"], status="待归因")
            j["state"] = "待归因"
            msg = "退回重新归因 #" + tid
        elif action == "review":
            req(
                j["state"] == "评分暂停" and d["reason"].strip(),
                "请填写评分争议复核结论",
            )
            if j.get("dispute"):
                a = j.pop("dispute")
                a["result"]["scoring_dispute"] = False
                write(root(j) / "verdicts" / a["file"], a["result"])
            for x in j["issues"].values():
                if x["owner"] == "评分":
                    x["handoff"] = d["reason"]
            msg = "人工确认原判分可信 · " + d["reason"]
            j["state"] = "暂停"
        elif action in ("analyze", "optimize"):
            req(
                j["cases"] and (j["selected"] or j.get("stage") == "analysis"),
                "请重新配置实验，Badcase 和完整评测集均不能为空",
            )
            req(
                j["exact"] and j["state"] not in ("评分暂停", "取消"),
                "请先复核或检查快照",
            )
            if action == "optimize":
                req(
                    groups(j)
                    and j["selected"]
                    and not j["missing_reg"]
                    and not any(c["status"] == "待归因" for c in j["cases"].values()),
                    "检查保护集、回归范围和未完成归因",
                )
            req(
                not (
                    action == "analyze"
                    and not j.get("flow")
                    and any(h["state"] == "验证中" for h in j["history"])
                ),
                "有待继续验证的候选",
            )
            j.update(
                state="分析中" if action == "analyze" else "迭代中", _start=time.time()
            )
            commit(j, j["state"], token)
            with (root(j) / "worker.log").open("a", encoding="utf8") as out:
                workers[id] = subprocess.Popen(
                    [
                        sys.executable,
                        "-B",
                        "-X",
                        "utf8",
                        str(ROOT / "iteration/validation.py"),
                        id,
                        action,
                    ],
                    stdout=out,
                    stderr=out,
                    cwd=ROOT,
                )

            def finish(proc):
                proc.wait()
                with lock:
                    if workers.get(id) is not proc:
                        return
                    workers.pop(id, None)
                    try:
                        state = fetch(id)
                    except ValueError:
                        return
                    if not busy(id) and state["state"] in ("分析中", "迭代中"):
                        state["state"] = "运行异常"
                        commit(state, "进程中断，请检查 worker.log")
                    save_report(state)

            threading.Thread(target=finish, args=(workers[id],), daemon=True).start()
            return summary(j)
        elif action == "route":
            req(
                j["state"] not in ("取消", "评分暂停")
                and not any(h["state"] == "验证中" for h in j["history"]),
                "不可改变冻结中的修复范围",
            )
            x = j["issues"][d["key"]]
            req(
                x["id"] not in j["reg"]
                and d["owner"] in OWNERS
                and d["reason"].strip(),
                "已验证的问题不能改组",
            )
            req(x["status"] != "已搁置", "请先恢复该问题")
            auto = d["owner"] in AUTO and x.get("kind") == "instruction"
            req(not auto or (x["card"] and d["group"].strip()), "缺少验收卡或批次")
            x.update(
                owner=d["owner"],
                category=d["category"],
                group=d["group"].strip(),
                depends=d.get("depends", []),
                status="待修复" if auto else "待人工",
                review=d["reason"],
            )
            req(set(x["depends"]) <= set(j["issues"]), "依赖不存在")
            list(
                TopologicalSorter(
                    {k: i["depends"] for k, i in j["issues"].items()}
                ).static_order()
            )
            req(
                not any(
                    any(dep in ids for k in ids for dep in j["issues"][k]["depends"])
                    for ids in groups(j)
                ),
                "批次内部不能互相依赖",
            )
            if x["owner"] == "评分":
                j["state"] = "评分暂停"
            update_cases(j)
            msg = (
                "人工分发 "
                + x["id"]
                + " · "
                + x["owner"]
                + " "
                + x["group"]
                + " · "
                + d["reason"]
            )
        elif action == "budget":
            opts = config(
                dict(
                    j["options"],
                    flow=j.get("flow"),
                    stage=j.get("stage"),
                    **{k: d[k] for k in ("calls", "minutes", "trials")},
                )
            )
            req(
                all(opts[k] >= j["options"][k] for k in ("calls", "minutes", "trials")),
                "只允许追加预算",
            )
            j["options"] = opts
            msg = "调整预算 " + encode(
                {k: opts[k] for k in ("calls", "minutes", "trials")}
            )
        elif action == "rollback":
            req(
                not j.get("published")
                and j["state"] in ("完成", "带待办完成", "暂停")
                and not any(h["state"] == "验证中" for h in j["history"]),
                "不可回滚活动或已发布版本",
            )
            accepted = [h for h in j["history"] if h["state"] == "已接受"]
            req(accepted, "无可回滚版本")
            h = accepted[-1]
            j["active"] = h["parent"]
            j["delta"] = (
                accepted[-2]["delta"]
                if len(accepted) > 1
                else {"客服": "", "模拟用户": ""}
            )
            h["state"] = "已回滚"
            for k in set(j["reg"]) - set(h["prior_reg"]):
                j["reg"].pop(k)
                j["issues"][k].update(status="待人工", handoff="人工回滚，需重新确认")
                j["cases"][j["issues"][k]["tid"]]["passed"] = False
            update_cases(j)
            j["state"] = "带待办完成"
            msg = "人工回滚 " + h["id"]
        elif action == "approve":
            req(
                not j.get("published")
                and j["state"] in ("带待办完成", "暂停", "待确认分组")
                and d["reason"].strip(),
                "无法审批当前候选",
            )
            h = next((x for x in j["history"] if x["id"] == d["key"]), None)
            req(
                h and h["state"] == "待人工审批" and h["parent"] == j["active"],
                "当前父版已变，请重新发起修复",
            )
            req(
                all(j["issues"][k]["status"] == "待人工" for k in h["issues"]),
                "问题状态已变化",
            )
            req(
                not any(x["state"] == "验证中" for x in j["history"]),
                "请先完成进行中的验证",
            )
            req(
                not h["delta"].get("tools")
                and all(
                    j["issues"][k].get("kind") == "instruction" for k in h["issues"]
                ),
                "只允许审批提示词修改",
            )
            for k in h["issues"]:
                j["issues"][k].update(status="待修复", handoff="")
            req(groups(j) == [h["issues"]], "先处理其他待修复批次")
            h.update(state="验证中", manual_approval=d["reason"])
            j["state"] = "待确认分组"
            update_cases(j)
            msg = "人工批准进入验证 " + h["id"] + " · " + d["reason"]
        elif action == "publish":
            publish(j)
            msg = "人工发布 " + encode(j["published"])
        else:
            raise ValueError("不支持的操作")
        commit(j, msg, token, publish=action == "publish")
        save_report(j)
        return summary(j)


@app.post("/op")
async def op(request: Request):
    if request.headers.get("x-local") != "1" or request.headers.get("origin") not in [
        None,
        "http://" + request.headers["host"],
    ]:
        raise HTTPException(403)
    try:
        return await run_in_threadpool(operation, await request.json())
    except Conflict as e:
        raise HTTPException(409, str(e))
    except (TypeError, KeyError, ValueError, OSError) as e:
        raise HTTPException(422, str(e))


import task_audit


@app.get("/jobs/{id}/task-audits")
def task_reviews(id: str):
    return task_audit.listing(fetch(id))


@app.post("/jobs/{id}/task-audits")
async def start_task_reviews(id: str, request: Request):
    if request.headers.get("x-local") != "1" or request.headers.get("origin") not in (
        None,
        "http://" + request.headers["host"],
    ):
        raise HTTPException(403)
    try:
        payload = await request.json()
        return await run_in_threadpool(task_audit.start, fetch(id), payload.get("keys"))
    except (KeyError, ValueError, TypeError, OSError) as exc:
        raise HTTPException(422, str(exc))
