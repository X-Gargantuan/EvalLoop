"""Automatic workflow for new experiments. All writes stay in the job namespace."""

from validation import *
from copy import deepcopy

BAD = (ValueError, KeyError, TypeError, AttributeError, IndexError)
DIAGNOSE = """逐次从实际失分项定位根因，参考路径不是唯一解，辅助工具匹配不参与判分时不能据此归因。用成功轨迹反证。同题同因合并，独立次因保留，不拆后果。每次失败恰好一个primary，每条证据引用失败试验及真实消息下标（从0起）。只给分析及建议。
{"issues":[{"owner":"客服|模拟用户|题目|评分|待确认","category":"类别","component":"定位","reason":"因果与反证","suggestion":"建议","kind":"instruction或code，工具实现必须code","evidence":[{"trial":0,"message":0,"primary":true}]}]}"""
CLUSTER = """复核全部问题。仅当对象、根因、修改逻辑及验收目标一致才合并。不同位置、工具不得合并。每个id恰好一次。误报需确凿反证。代码、评分、证据不足、需猜测用户意图均上报。只有明确可靠的题目修订或行为指令可自动修改。为每个批次给出专项验收要求。
{"groups":[{"ids":["完整id"],"name":"批次","why":"依据","route":"自动修复|上报人工|误报","card":{"trigger":"触发条件","expected":"合法结果","forbidden":"违例"}}]}"""


def diagnose_one(j, tid):
    ev = evidence(j, tid)
    error = ""
    for _ in range(3):
        try:
            data = call(
                j,
                "diagnosis",
                DIAGNOSE,
                dict(**ev, policy=policy(j), retry=error),
                context(j, tid),
            )
            for x in data["issues"]:
                req(
                    isinstance(x["suggestion"], str)
                    and x["suggestion"].strip()
                    and x["kind"] in ("instruction", "code"),
                    "需提供修复建议和类型",
                )
                x.update(
                    card=dict(trigger="待聚类", expected="待聚类", forbidden="待聚类"),
                    confidence="high",
                )
            rows = check_issues(j, tid, data, ev)
            for x, y in zip(rows, data["issues"]):
                x.update(
                    suggestion=y["suggestion"],
                    status="已归因",
                    confidence="未评级",
                    risk="未评级",
                    card={},
                    card_hash="",
                )
                x.pop("handoff", None)
            return rows
        except BAD as e:
            error = str(e)[:160]
    return [
        dict(
            owner="待确认",
            category="归因失败",
            reason=error,
            component="归因",
            tid=tid,
            kind="code",
            suggestion="人工排查",
            status="已归因",
            card={},
            group="",
            depends=[],
            evidence=[],
        )
    ]


def exclude(j):
    blocked = {x["tid"] for x in j["issues"].values() if x["status"] == "待人工"}
    for x in j["issues"].values():
        if x["tid"] in blocked and x["status"] in ("待修复", "已归因"):
            x.update(status="待人工", handoff="同题有上报项，整题退出自动队列")
    update_cases(j)
    for tid, c in j["cases"].items():
        if all(
            x["status"] == "误报已关闭" for x in j["issues"].values() if x["tid"] == tid
        ):
            c["status"] = "误报已关闭"
    for tid in blocked:
        j["cases"][tid]["status"] = "已上报人工"


def distribute(j, subset=None):
    issues = j["issues"] if subset is None else subset
    error = ""
    for _ in range(3):
        try:
            batches = call(
                j,
                "clustering",
                (
                    CLUSTER.split("为每个批次")[0].replace("误报需确凿反证。", "")
                    + "客服行为错误即使仅失败一次也应尝试自动修复提示词，不能当误报。存在争议、归因不可信则上报，禁止直接关闭。参考答案与用户合法选择冲突按题目处理，非评分器故障。可交给题目修复专家核查；若需要猜测用户意图则上报，不能强改答案。"
                    + '返回 {"groups":[{"ids":["完整id"],"name":"名称","why":"依据","route":"自动修复|上报人工"}]}'
                    if j.get("flow") == 4
                    else CLUSTER
                ),
                dict(
                    issues=(
                        issues
                        if subset is None
                        else {
                            k: dict(x, status="已归因", group="", why="")
                            for k, x in issues.items()
                        }
                    ),
                    retry=error,
                ),
            )["groups"]
            req(
                sorted(k for b in batches for k in b["ids"]) == sorted(issues),
                "漏项或重复",
            )
            for b in batches:
                req(
                    len({issues[k]["owner"] for k in b["ids"]}) == 1
                    and b["name"]
                    and b["why"]
                    and b["route"] in ("自动修复", "上报人工", "误报"),
                    "无效分组",
                )
                if j.get("flow") == 4:
                    req(
                        b["route"] != "误报",
                        "不得关闭真实失败，请重新选择自动修复或上报人工",
                    )
                if j.get("flow") != 4 and b["route"] == "自动修复":
                    req(
                        all(b["card"][k] for k in ("trigger", "expected", "forbidden")),
                        "缺少验收目标",
                    )
            break
        except BAD as e:
            error = str(e)[:160]
    else:
        batches = [
            dict(ids=[k], name="分组失败", why=error, route="上报人工") for k in issues
        ]
    offset = 0
    if subset is not None:
        offset = len(j["issues"])
        for x in issues.values():
            j.setdefault("prior_routes", {})[x["id"]] = dict(
                group=x["group"],
                why=x["why"],
                report=j.get("reports", {}).pop(x["group"], None),
            )
    for n, b in enumerate(batches, 1 + offset):
        route = b["route"]
        if (
            any(
                issues[k]["owner"] not in (*AUTO, "题目") or issues[k]["kind"] == "code"
                for k in b["ids"]
            )
            and route != "误报"
        ):
            route = "上报人工"
        for k in b["ids"]:
            x = issues[k]
            card = b.get("card") or {}
            x.update(
                group=f"B{n} · " + b["name"],
                why=b["why"],
                card=card,
                card_hash=sha(card),
                status={
                    "自动修复": "待修复",
                    "上报人工": "待人工",
                    "误报": "误报已关闭",
                }[route],
            )
            if j.get("flow") == 4:
                x.pop("card", None)
                x.pop("card_hash", None)
            if route == "上报人工":
                x["handoff"] = b["why"]
    exclude(j)
    j["queued"] = True
    plan = [list(ids) for ids in groups(j)]
    if subset is None:
        j["batch_plan"] = plan
    else:
        j["batch_plan"].extend(ids for ids in plan if ids[0] in subset)


def task_patch(j, ids):
    targets = {j["issues"][k]["tid"] for k in ids}
    ev = {tid: evidence(j, tid) for tid in targets}
    data = dict(
        evidence=ev,
        policy=policy(j),
        issues=[j["issues"][k] for k in ids],
        feedback=[h.get("feedback") for h in j["history"] if h["issues"] == ids],
    )
    plan = call(
        j,
        "repair",
        skill("task")
        + repair_context(j, ids, data)
        + """题目修订。只根据独立证据修正描述、已知信息、剧本或参考动作参数。禁止新增偏好、泄露答案、改变考点、迁就客服或放宽判分。证据不足返回abstain=true。返回 {"plan":"依据","edits":{"题号":{"instructions":{"reason_for_call":"修订全文"},"arguments":{"原action_id":{"完整参数":"值"}}}}}，未改字段省略。""",
        data,
    )
    if j.get("flow") == 4:
        check_decision(plan, data)
    req(
        not plan.get("abstain") and set(plan["edits"]) == targets,
        "题目证据不足或范围错误",
    )
    tasks = {}
    for tid, edit in plan["edits"].items():
        t = deepcopy(ev[tid]["task"])
        fields = t["user_scenario"]["instructions"]
        req(set(edit) <= {"instructions", "arguments"}, "超出修改范围")
        for key, value in edit.get("instructions", {}).items():
            req(
                key in fields
                and key in ("reason_for_call", "task_instructions", "known_info")
                and isinstance(value, str)
                and value.strip(),
                "剧本字段无效",
            )
            fields[key] = value
        actions = {x["action_id"]: x for x in t["evaluation_criteria"]["actions"] or []}
        for key, value in edit.get("arguments", {}).items():
            req(set(value) == set(actions[key]["arguments"]), "参考参数结构变化")
            actions[key]["arguments"] = value
        req(t != ev[tid]["task"], "无题目变化")
        tasks[tid] = t
    if j.get("stage") == "repair":
        return (
            tasks,
            plan["plan"],
            dict(reason="已检查字段与结构，语义审查在单点验证前执行"),
        )
    audit = call(
        j,
        "repair" if j.get("flow") == 4 else "review",
        '独立审核修订。检查真实实体、约束充分、符合政策、保留难度与原始意图、无答案泄露。不得以唯一参考答案倒推用户偏好。证据不足拒绝。返回 {"decision":"approve或revise","reason":"理由"}',
        dict(**data, revised=tasks),
    )
    req(audit["decision"] == "approve", audit["reason"])
    return tasks, plan["plan"], audit


def task_gate(j, h, cards):
    ids = sorted({x["tid"] for x in cards.values()})
    n = j["options"]["repeat"]
    g = h["gates"]["单点"] = dict(ids=ids, n=n, state="验证中", rows=[])
    results = run(j, h, "题目单点", ids, h["delta"], n)
    g["rows"] = [dict(candidate=v) for v in results]
    for v in results:
        verdict = call(
            j,
            "verification",
            '只验收题目质量。检查可执行、剧本一致、判分可达，区分独立客服失败，不能仅因通过就认定题目合理。返回 {"valid":true,"reason":"依据"}',
            dict(task=h["patch"][v["tid"]], trace=load_trace(j, v), policy=policy(j)),
        )
        v["assessment"] = verdict
        req(verdict["valid"] is True, verdict["reason"])
    g["state"] = "通过"
    return True


def pipeline(j):
    if not j.get("queued"):
        j["phase"] = "归因"
        run_diff(j)
        for tid, c in j["cases"].items():
            if c["status"] != "待归因":
                continue
            j["phase"] = "归因 #" + tid
            checkpoint(j, "归因 #" + tid)
            for x in diagnose_one(j, tid):
                k = j["id"] + "-" + str(len(j["issues"]) + 1)
                j["issues"][k] = dict(x, id=k)
            update_cases(j)
            checkpoint(j, "已归因 #" + tid)
        j["phase"] = "聚类与分发"
        checkpoint(j, j["phase"])
        distribute(j)
    exclude(j)
    j["state"] = "迭代中"
    checkpoint(j, "自动推进修复队列")
    while groups(j):
        ids = groups(j)[0]
        cards = {k: j["issues"][k] for k in ids}
        row = next(iter(cards.values()))
        owner = row["owner"]
        kind = {"题目": "tasks", "客服": "agent", "模拟用户": "framework"}[owner]
        old = [a for a in j["history"] if a["issues"] == ids]
        h = old[-1] if old and old[-1]["state"] == "验证中" else None
        if not h:
            attempts = j.setdefault("attempts", {}).setdefault(row["group"], [])
            if len(attempts) >= j["options"]["limit"]:
                handoff(j, ids, "重试已耗尽 · " + attempts[-1])
                exclude(j)
                continue
            j["phase"] = "修复 · " + row["group"]
            for x in cards.values():
                j["cases"][x["tid"]]["status"] = "生成修复方案"
            checkpoint(j, j["phase"])
            try:
                patch, reason, audit = (task_patch if kind == "tasks" else propose)(
                    j, ids
                )
            except BAD as e:
                attempts.append(str(e)[:300])
                checkpoint(j, "修复重试 · " + attempts[-1])
                continue
            path = root(j) / "candidates"
            key = allocate(kind, path, j["active"][kind])
            delta = deepcopy(j["delta"])
            if kind == "tasks":
                delta.setdefault("tasks", {}).update(patch)
                rows = read(src(j) / "base/tasks.json")
                for r in rows:
                    r["task"] = delta["tasks"].get(r["id"], r["task"])
                write(path / key / "tasks.json", rows)
            else:
                delta[owner] = (
                    delta[owner].replace(audit["old"], patch).strip()
                    if audit.get("operation", "ADD") != "ADD"
                    else (delta[owner] + "\n" + patch).strip()
                )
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
                attempt=len(attempts) + 1,
            )
            write(path / key / "candidate.json", h)
            note(path / key, row["group"], j["active"][kind], reason)
            attempts.append(key)
            j["history"].append(h)
            checkpoint(j, "候选已保存 " + key)
        for stage, scope in [("单点", cards)] + (
            [] if kind == "tasks" else [("回归", j["reg"]), ("完整集", {})]
        ):
            if h["gates"].get(stage, {}).get("state") in ("通过", "无历史项"):
                continue
            j["phase"] = stage + "验证 · " + h["id"]
            for x in cards.values():
                j["cases"][x["tid"]]["status"] = stage + "验证中"
            checkpoint(j, j["phase"])
            try:
                ok = (
                    task_gate(j, h, cards)
                    if kind == "tasks"
                    else validate(j, h, stage, scope)
                )
            except BAD as e:
                ok = False
                h["feedback"] = str(e)[:300]
            if not ok:
                h["state"] = "已拒绝"
                h["gates"].setdefault(stage, dict(ids=[], n=0, rows=[])).update(
                    state="未通过", reason=h["feedback"]
                )
                j["attempts"][row["group"]][-1] = h["feedback"]
                checkpoint(j, h["feedback"])
                break
        else:
            h["prior_reg"] = list(j["reg"])
            for k, x in cards.items():
                x.update(status="已修复", version=h["id"])
                if kind != "tasks":
                    j["reg"][k] = dict(x)
                j["cases"][x["tid"]].update(
                    version=h["id"],
                    passed=all(
                        r["candidate"]["score"] == 1
                        for r in h["gates"]["单点"]["rows"]
                        if r["candidate"]["tid"] == x["tid"]
                    ),
                )
            j.update(active=h["version"], delta=h["delta"])
            h["state"] = "已接受"
            update_cases(j)
            checkpoint(j, "接受 " + h["id"])
    exclude(j)
    j["phase"] = "自动队列结束"
    j["state"] = (
        "完成"
        if all(c["status"] == "已解决" for c in j["cases"].values())
        else "带待办完成"
    )
    commit(j, j["state"])
