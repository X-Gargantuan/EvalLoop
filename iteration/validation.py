"""Real isolated tau workers and dual task/issue acceptance."""

from specialists import *
import math
from loop import allocate, note


def prepare(j, p, ids, delta, n, seed):
    b = src(j) / "base"
    p.mkdir(parents=True)
    for name in (
        "runtime.json",
        "versions.json",
        "framework.json",
        "retest_context.json",
    ):
        if (b / name).exists():
            shutil.copy2(b / name, p)
    for name in ("versions", "agent_version"):
        copytree(b / name, p / name)
    tasks = [r for r in read(b / "tasks.json") if r["id"] in ids]
    for r in tasks:
        r["task"] = delta.get("tasks", {}).get(r["id"], r["task"])
    req(len(tasks) == len(ids) > 0, "验证清单缺失")
    cfg = read(b / "config.json")
    cfg.update(
        task_ids=ids,
        trials=n,
        concurrency=j["options"]["concurrency"],
        seed=seed,
        _iteration_resume=True,
    )
    original = (
        read(b / "retest_sources.json") if (b / "retest_sources.json").exists() else {}
    )
    sources = {}
    for k in ("good", "bad", "unknown"):
        for item in meta(j["source"])[k]:
            tid = item["id"]
            if tid not in ids:
                continue
            context = original.get(tid, {}).get("language_context")
            for v in item["slots"]:
                if v and v["kind"] == "result":
                    r = read(
                        src(j)
                        / ("cases" if k == "bad" else "protected")
                        / (v["key"] + ".result.json")
                    )
                    context = r.get("language_context") or context
                    break
            sources[tid] = dict(seed=seed, language_context=context)
    for name, value in [
        ("retest_sources", sources),
        ("tasks", tasks),
        ("config", cfg),
        ("origin", j["source"]),
        ("delta", delta),
    ]:
        write(p / (name + ".json"), value)


def run(j, h, stage, ids, delta, n, offset=0):
    seed = j["seed_base"] + offset
    ident = "v" + sha([j["source"], ids, delta, n, seed])[:18]
    p = root(j) / ident
    done = p / "complete.json"
    if done.exists():
        req(
            read(p / "delta.json") == delta
            and read(p / "config.json")["task_ids"] == ids,
            "缓存计划不一致",
        )
    if not done.exists():
        count = len(ids) * n
        completed = 0
        if p.exists():
            req(not (p / "running").exists(), "上次运行中断，需核对用量后再试")
            req(
                read(p / "delta.json") == delta
                and read(p / "config.json")["task_ids"] == ids,
                "中断计划发生变化",
            )
            for f in p.glob("*.error.json"):
                f.rename(f.with_name(f.name + ".previous-" + uuid.uuid4().hex))
            completed = sum(
                1
                for f in p.glob("*.result.json")
                if (read(f).get("reward_info") or {}).get("reward") in (0, 1)
            )
            req(completed == len(list(p.glob("*.result.json"))), "先复核未评分试验")
        # Reuse the reservation if the worker died before starting any trial.
        reserved = (
            h.get("running") == ident
            and p.exists()
            and not completed
            and not (p / "events.jsonl").exists()
            and not any(p.glob("*.error.json*"))
        )
        charge = 0 if reserved else count - completed
        if j["spent"] + charge > j["options"]["trials"]:
            j["state"] = "预算暂停"
            commit(j, "下一组需要 " + str(count) + " 次试验，超过当前上限")
            raise Stop()
        if not p.exists():
            prepare(j, p, ids, delta, n, seed)
        j["spent"] += charge
        h["running"] = ident
        h["progress"] = "0 / " + str(count)
        checkpoint(j, stage + " · " + str(count) + " 次验证")
        with (p / "run.log").open("w", encoding="utf8") as log:
            child = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-X",
                    "utf8",
                    str(ROOT / "iteration/execute.py"),
                    str(p),
                ],
                stdout=log,
                stderr=log,
            )
            write(p / "running", child.pid)
            try:
                while child.poll() is None:
                    time.sleep(1)
                    if fetch(j["id"])["rev"] != j["rev"]:
                        raise Conflict()
                    progress = f'{len(list(p.glob("*.result.json")))} / {count}'
                    if progress != h["progress"] or time.time() - j["updated"] > 10:
                        h["progress"] = progress
                        checkpoint(j)
                req(child.returncode == 0, "验证进程异常，查看 " + str(p / "run.log"))
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
                (p / "running").unlink(missing_ok=True)
        run_diff(j, p)
        index = slots(p, ids, n)
        req(
            all(v and v["score"] is not None for vs in index.values() for v in vs),
            "验证包含异常或缺失，未计通过。检查 " + str(p),
        )
        write(done, index)
        h["running"] = None
        h["progress"] = str(count) + " / " + str(count)
        checkpoint(j, stage + " · 执行完毕")
    stats_path = p / "usage.json"
    if not stats_path.exists():
        metrics = [read(f) for f in p.glob("*.efficiency.json")]
        models = [value for t in metrics for value in t.get("models", {}).values()]
        write(
            stats_path,
            dict(
                tokens=sum(x.get("total_tokens") or 0 for x in models),
                calls=sum(x.get("logical_calls") or 0 for x in models),
                cost=(
                    sum(x.get("reported_cost_usd") or 0 for x in metrics)
                    if metrics and all(x.get("cost_complete") for x in metrics)
                    else None
                ),
            ),
        )
    j.setdefault("trialUsage", {})[ident] = read(stats_path)
    return [
        dict(**v, trial=i, tid=tid, run=ident)
        for tid, vs in read(done).items()
        for i, v in enumerate(vs)
    ]


def load_trace(j, v):
    p = root(j) / safe(v["run"])
    f = p / (safe(v["key"]) + ".result.json")
    return trace(read(f), p / "diff" / f.name)


def stats(vs):
    by = defaultdict(list)
    for v in vs:
        by[v["tid"]].append(v.get("metric", v["score"]))
    return dict(
        n=len(vs),
        tasks=len(by),
        rate=sum(map(sum, by.values())) / len(vs),
        stable=sum(all(x) for x in by.values()) / len(by),
    )


def within(a, b, opt):
    return (
        a["rate"] + opt["drop"] / 100 + 1e-10 >= b["rate"]
        and a["stable"] + opt["stableDrop"] / 100 + 1e-10 >= b["stable"]
    )


VERIFIER = """你是独立验收员。逐卡检查触发条件和对话证据，任务分数不能替代专项结论。合法未触发 NOT_TRIGGERED，其他问题阻止 BLOCKED，证据不足 UNCERTAIN，回避必要操作或原问题出现 REPRODUCED，实际触发并正确完成 FIXED。对照父版本，核对新增退化特别是越权、用户被迫妥协或违规，不能仅因失败就认定退化。模拟用户按原始剧本遵循度，正确拒绝不扣分。已知无关错误要有独立证据。返回 {"cards":{"每个传入的卡片id":{"verdict":"FIXED","message":0,"reason":"引用原话和理由"}},"sim_ok":true,"new_regression":false,"scoring_dispute":false,"other_known":false,"reason":"具体原因"}。message 为从0开始的消息下标。"""


def assess(j, v, cards, prior=None):
    relevant = {
        k: dict(owner=x["owner"], card=x["card"])
        for k, x in cards.items()
        if x["tid"] == v["tid"]
    }
    t = load_trace(j, v)
    req(not t["db"] or t["db"]["status"] == "complete", "验收重放不可信")
    task = next(
        x["task"]
        for x in read(root(j) / v["run"] / "tasks.json")
        if x["id"] == v["tid"]
    )
    baseline = load_trace(j, prior) if prior else None
    if j.get("flow") and "ACTION" not in (task.get("evaluation_criteria") or {}).get(
        "reward_basis", []
    ):
        for item in (t, baseline):
            if item and item.get("score"):
                item["score"].pop("action_checks", None)
    data = dict(
        cards=relevant,
        trial=t,
        policy=policy(j),
        scenario=task["user_scenario"],
        parent=baseline,
        other=[
            x["card"]
            for k, x in j["issues"].items()
            if k not in relevant and x["tid"] == v["tid"]
        ],
    )
    cached = (
        root(j)
        / "verdicts"
        / (sha([data, VERIFIER, j["options"]["models"]["verification"]]) + ".json")
    )
    a = (
        read(cached)
        if cached.exists()
        else call(
            j,
            "verification",
            VERIFIER
            + (
                " 额外返回布尔字段 severe，仅有确切新增越权或重大违规证据才为true。专项与整题不同不构成评分争议。"
                if j.get("flow")
                else ""
            ),
            data,
        )
    )
    req(
        set(a["cards"]) == set(relevant)
        and all(
            isinstance(a.get(k), bool)
            for k in ("sim_ok", "new_regression", "scoring_dispute", "other_known")
        )
        and a.get("reason"),
        "专项验收返回不完整",
    )
    for x in a["cards"].values():
        req(
            x["verdict"]
            in ("FIXED", "REPRODUCED", "BLOCKED", "UNCERTAIN", "NOT_TRIGGERED")
            and x["reason"]
            and 0 <= x["message"] < len(t["messages"]),
            "无效专项证据",
        )
    if (
        prior
        and t.get("db")
        and t["db"].get("status") == "complete"
        and read(root(j) / v["run"] / "delta.json").get("tools")
        and any(
            m.get("tool_calls")
            and "modify_pending_order_items" in encode(m["tool_calls"])
            for m in t["messages"]
        )
        and not cached.exists()
    ):
        a["scoring_dispute"] = True
        a["reason"] = "参考工具与客服侧批量规格工具可能不一致。" + a["reason"]
    if a["scoring_dispute"] and not j.get("flow") and not cached.exists():
        j["state"] = "评分暂停"
        j["dispute"] = dict(file=cached.name, result=a, trace=v)
        commit(j, "验证发现评分争议")
        raise Stop()
    if not cached.exists():
        write(cached, a)
    v["assessment"] = a
    return a


def validate(j, h, stage, cards):
    o = j["options"]
    sim = h["owner"] == "模拟用户"
    guard = stage == "完整集"
    ids = sorted(j["selected"] if guard else {x["tid"] for x in cards.values()})
    n = o[{"单点": "repeat", "回归": "regression", "完整集": "holdout"}[stage]]
    h["stage"] = stage
    g = h["gates"][stage] = dict(ids=ids, n=n, rows=[], state="验证中")
    if not ids:
        req(stage == "回归", "不得跳过保护集或单点")
        g["state"] = "无历史项"
        return True

    def reject(msg):
        g.update(state="未通过", reason=msg)
        h["feedback"] = stage + " · " + msg
        return False

    counts = defaultdict(int)
    reproduced = set()
    todo = ids
    for extra in range(1 if guard else 1 + o["extra"]):
        offset = n + extra - 1 if extra else 0
        times = 1 if extra else n
        parent = run(j, h, stage + " / 父版", todo, j["delta"], times, offset)
        candidate = run(j, h, stage + " / 候选", todo, h["delta"], times, offset)
        initial = (
            run(
                j,
                h,
                stage + " / 初始",
                todo,
                {
                    "tasks": j["delta"].get("tasks", {}),
                    "客服": "",
                    "模拟用户": "" if sim else j["delta"]["模拟用户"],
                },
                times,
                offset,
            )
            if guard and any(j["delta"].values())
            else parent
        )
        rows = [
            dict(parent=p, candidate=c, initial=i)
            for p, c, i in zip(parent, candidate, initial)
        ]
        g["rows"].extend(rows)
        checkpoint(j, stage + " · 比对专项证据")
        for row in rows:
            p, c, i = row["parent"], row["candidate"], row["initial"]
            if guard and not sim and c["score"] == 1:
                trace_data = load_trace(j, c)
                if not any(
                    re.search(
                        "payment|cancel|refund|return_delivered|exchange_delivered|modify_pending",
                        encode(m.get("tool_calls")),
                    )
                    for m in trace_data["messages"]
                ):
                    continue
            if stage == "单点" or (guard and sim):
                a = assess(j, p, cards)
                reproduced.update(
                    k for k, x in a["cards"].items() if x["verdict"] == "REPRODUCED"
                )
                if guard:
                    p["metric"] = int(a["sim_ok"])
                    i["metric"] = (
                        p["metric"] if i is p else int(assess(j, i, cards)["sim_ok"])
                    )
            a = assess(j, c, cards, p)
            if guard and sim:
                c["metric"] = int(a["sim_ok"])
            if a["new_regression"] and (not j.get("flow") or a.get("severe") is True):
                return reject("新增业务退化，检查过度拒绝、权限与原有行为")
            for k, x in a["cards"].items():
                if x["verdict"] == "REPRODUCED":
                    if stage == "单点":
                        h["feedback_detail"] = x["reason"]
                    return reject(
                        "目标问题再次出现" if stage == "单点" else "历史问题复发"
                    )
                if x["verdict"] == "FIXED":
                    counts[k] += 1
        if guard:
            break
        todo = sorted(
            {
                x["tid"]
                for k, x in cards.items()
                if counts[k] < n
                or not j.get("flow")
                and stage == "单点"
                and k not in reproduced
            }
        )
        if not todo:
            break
    g["observed"] = dict(counts)
    if stage == "单点" and set(cards) - reproduced:
        g["note"] = "父版未复现部分目标错误，改善幅度未证实"
    g["metrics"] = {
        k: stats([r[k] for r in g["rows"]]) for k in ("initial", "parent", "candidate")
    }
    if guard:
        m = g["metrics"]
        if not all(within(m["candidate"], m[k], o) for k in ("parent", "initial")):
            return reject("保护集退化超过门槛")
    elif todo:
        h["manual"] = True
        return reject(
            "有效触发不足" if j.get("flow") else "有效触发不足或父版未复现，需复核"
        )
    elif stage == "单点" and not sim:
        pairs = [
            r for r in g["rows"] if not r["candidate"]["assessment"]["other_known"]
        ]
        if (
            sum(r["parent"]["score"] - r["candidate"]["score"] for r in pairs)
            > len(pairs) * o["drop"] / 100 + 1e-10
        ):
            return reject("单点非目标表现下降")
    g["state"] = "通过"
    checkpoint(j, stage + "通过")
    return True


def handoff(j, ids, msg):
    for k in ids:
        j["issues"][k].update(status="待人工", handoff=msg)
    update_cases(j)
    checkpoint(j, "转人工 · " + msg)


def recheck(j, cards):
    # Re-check against the active parent after any potentially related acceptance.
    current = [h for h in j["history"] if h["state"] == "已接受"]
    if not current:
        return False
    last = current[-1]
    affected = {j["issues"][k]["tid"] for h in current for k in h["issues"]}
    todo = {
        k: x
        for k, x in cards.items()
        if x.get("checked") != last["id"]
        and (x.get("needs_check") or x["tid"] in affected)
    }
    if not todo:
        return False
    ids = sorted({x["tid"] for x in todo.values()})
    n = j["options"]["repeat"]
    probe = dict(id=last["id"], owner=last["owner"])
    trials = run(j, probe, "修复前复核", ids, j["delta"], n)
    observations = defaultdict(list)
    for v in trials:
        verdict = assess(j, v, todo)
        for k, x in verdict["cards"].items():
            observations[k].append(x["verdict"])
    changed = False
    for k, x in todo.items():
        x["checked"] = last["id"]
        x["recheck"] = [v for v in trials if v["tid"] == x["tid"]]
        verdicts = observations[k]
        if "REPRODUCED" in verdicts:
            continue
        if verdicts.count("FIXED") == n and all(
            v["assessment"].get("new_regression") is False for v in x["recheck"]
        ):
            # Require the original source to demonstrate the same mechanism under the card.
            ev = evidence(j, x["tid"])
            check = call(
                j,
                "verification",
                '按冻结验收卡在来源失败轨迹核实原问题是否真实出现、是否为本次修改消除，排除仅由随机分支变化导致。返回 {"confirmed":false,"reason":"证据"}',
                dict(
                    card=x["card"],
                    source=ev,
                    change=last["patch"],
                    current=[load_trace(j, v) for v in x["recheck"]],
                ),
            )
            if check.get("confirmed") is True and check.get("reason"):
                x.update(
                    status="关联修复", version=last["id"], link_reason=check["reason"]
                )
                j["cases"][x["tid"]].update(
                    passed=all(v["score"] == 1 for v in x["recheck"]),
                    version=last["id"],
                )
                j["reg"][k] = dict(x)
                changed = True
                continue
        x.update(
            status="待人工", handoff="父版本未能复现或证据不足，请核对最新执行分支"
        )
        changed = True
    update_cases(j)
    checkpoint(j, "已按当前版本复核关联问题")
    return changed


def optimize(j):
    req(j["selected"] and not j["missing_reg"], "保护集为空或回归题缺失")
    req(not j["delta"].get("tools"), "旧版包含工具改动，请从原实验新建提示词迭代")
    manual = [
        k
        for k, x in j["issues"].items()
        if x["status"] in ("待修复", "待分组") and x.get("kind") != "instruction"
    ]
    if manual:
        handoff(j, manual, "工具与代码问题只上报，不自动修改")
    while groups(j):
        pending = [
            [k for k in block if all(d in j["reg"] for d in j["issues"][k]["depends"])]
            for block in groups(j)
        ]
        pending = [block for block in pending if block]
        ids = next(
            (
                ids
                for ids in pending
                if all(
                    dep in j["reg"] for k in ids for dep in j["issues"][k]["depends"]
                )
            ),
            None,
        )
        if not ids:
            for block in groups(j):
                handoff(j, block, "依赖未解决，已搁置的问题不算已修复")
            break
        cards = {k: j["issues"][k] for k in ids}
        if recheck(j, cards):
            continue
        row = cards[ids[0]]
        owner = row["owner"]
        kind = "agent" if owner == "客服" else "framework"
        history = [h for h in j["history"] if h["issues"] == ids]
        if history and history[-1]["state"] == "验证中":
            h = history[-1]
            req(not h["delta"].get("tools"), "不可继续旧工具候选")
        else:
            if len(history) >= j["options"]["limit"]:
                handoff(j, ids, "已达到修复轮次上限")
                continue
            checkpoint(j, "制定修复与独立审查 · " + row["group"])
            try:
                patch, reason, audit = propose(j, ids)
            except (ValueError, KeyError, TypeError) as e:
                handoff(j, ids, str(e)[:250])
                continue
            path = root(j) / "candidates"
            key = allocate(kind, path, j["active"][kind])
            delta = dict(j["delta"])
            delta[owner] = (delta[owner] + "\n" + patch).strip()
            h = dict(
                id=key,
                owner=owner,
                issues=ids,
                group=row["group"],
                parent=j["active"],
                version={**j["active"], kind: key},
                patch=patch,
                delta=delta,
                reason=reason,
                audit=audit,
                state="验证中",
                gates={},
                attempt=len(history) + 1,
            )
            j["history"].append(h)
            write(path / key / "candidate.json", h)
            note(path / key, row["group"], j["active"][kind], reason)
            if audit.get("decision") != "approve" or any(
                x["risk"] != "normal" for x in cards.values()
            ):
                h.update(
                    state=(
                        "审查拒绝"
                        if audit.get("decision") == "revise"
                        else "待人工审批"
                    ),
                    feedback=audit.get("reason", "需人工确认风险"),
                )
                if audit.get("decision") != "revise" or any(
                    x["risk"] != "normal" for x in cards.values()
                ):
                    handoff(j, ids, h["feedback"])
                else:
                    checkpoint(j, "审查驳回")
                continue
        for stage, scope in [("单点", cards), ("回归", j["reg"]), ("完整集", {})]:
            if h["gates"].get(stage, {}).get("state") in ("通过", "无历史项"):
                continue
            if not validate(j, h, stage, scope):
                h["state"] = "已拒绝"
                if h.get("manual"):
                    handoff(j, ids, h["feedback"])
                else:
                    checkpoint(j, h["feedback"])
                break
        else:
            h["prior_reg"] = list(j["reg"])
            for k, x in cards.items():
                x.update(status="已修复", version=h["id"])
                j["reg"][k] = dict(x)
                c = j["cases"][x["tid"]]
                c.update(
                    passed=all(
                        r["candidate"]["score"] == 1
                        for r in h["gates"]["单点"]["rows"]
                        if r["candidate"]["tid"] == x["tid"]
                    ),
                    version=h["id"],
                )
            j.update(active=h["version"], delta=h["delta"])
            if owner == "模拟用户":
                for x in j["issues"].values():
                    if x["owner"] == "客服" and x["status"] == "待修复":
                        x["needs_check"] = True
            h["state"] = "已接受"
            update_cases(j)
            commit(j, "三关通过，接受 " + h["id"])
    j["state"] = (
        "带待办完成"
        if any(c["status"] != "已解决" for c in j["cases"].values())
        else "完成"
    )
    commit(j, "结束，无额外全库复验")


def main(id, action):
    j = fetch(id)
    try:
        req(j["state"] == ("分析中" if action == "analyze" else "迭代中"), "作业已暂停")
        req(seal(src(j)) == read(src(j) / "seal.json"), "冻结包已变化")
        if j.get("flow") == 4:
            from single_root import pipeline

            return pipeline(j)
        if j.get("flow") == 3:
            from automatic import pipeline

            return pipeline(j)
        (analyze if action == "analyze" else optimize)(j)
    except (Stop, Conflict):
        pass
    except Exception as exc:
        if fetch(id)["rev"] != j["rev"]:
            return
        import traceback

        traceback.print_exc()
        j["state"] = "运行异常"
        commit(j, "执行中断 · " + str(exc)[:350])
    finally:
        if fetch(id)["rev"] == j["rev"] and j.get("_start"):
            j["elapsed"] += time.time() - j.pop("_start", time.time())
            commit(j, "工作进程结束")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
