"""Candidate-only validation and non-authoritative reports, protocol 4."""

from automatic import *


def diagnose_one(j, tid):
    ev = evidence(j, tid)
    failed = {
        r["trial"]: len(r["messages"])
        for r in ev["trials"]
        if (r["score"] or {}).get("reward") == 0
    }
    err = ""
    for _ in range(3):
        try:
            x = call(
                j,
                "diagnosis",
                """每题只返回一个最早导致实际失分的独立根因，跨试验优先频次最高者，同频优先上游。对照成功轨迹，其他异常只作备注。参考路径非唯一，辅助检查不参与判分不得据其归因。工具实现错误必须标code。参考动作、期望字段、题目断言文本有错或未覆盖合法分支、剧本缺少约束，均标owner题目、kind instruction，不能因DB不匹配归为评分。仅评分逻辑错误或裁判误读证据才属评分。题目和评分争议必填fault_location取reference、scenario、rubric、comparator或judge，并给出fault_evidence，说明依据。返回 {"owner":"客服|模拟用户|题目|评分|待确认","kind":"instruction或code","category":"类型","component":"位置","reason":"因果","suggestion":"修复建议","evidence":[{"trial":0,"message":0}],"notes":"其他异常"}。证据引用支持主因的失败试验及消息原始下标。""",
                dict(**ev, policy=policy(j), retry=err),
                context(j, tid),
            )
            if x.get("owner") in ("评分", "题目"):
                loc = x.get("fault_location")
                req(
                    loc in ("reference", "scenario", "rubric", "comparator", "judge")
                    and isinstance(x.get("fault_evidence"), str)
                    and x["fault_evidence"].strip(),
                    "请区分题目内容与评分执行，提供fault_location、fault_evidence",
                )
                x["owner"] = "评分" if loc in ("comparator", "judge") else "题目"
                x["kind"] = "code" if x["owner"] == "评分" else "instruction"
            req(
                x["owner"] in OWNERS
                and x["kind"] in ("instruction", "code")
                and all(
                    isinstance(x[k], str) and x[k].strip()
                    for k in ("category", "component", "reason", "suggestion")
                ),
                "分类或根因无效",
            )
            req(
                x["evidence"]
                and all(
                    e["trial"] in failed and 0 <= e["message"] < failed[e["trial"]]
                    for e in x["evidence"]
                ),
                "证据下标无效",
            )
            break
        except BAD as e:
            err = str(e)[:160]
    else:
        x = dict(
            owner="待确认",
            category="归因失败",
            reason=err,
            component="分析",
            kind="code",
            suggestion="人工核查",
            evidence=[],
        )
    return [
        dict(
            {
                k: x.get(k)
                for k in (
                    "owner",
                    "category",
                    "reason",
                    "suggestion",
                    "component",
                    "kind",
                    "evidence",
                    "notes",
                    "fault_location",
                    "fault_evidence",
                )
            },
            tid=tid,
            status="已归因",
            group="",
            depends=[],
        )
    ]


def gate(j, h, stage, ids):
    n = {
        "单点": j["options"]["repeat"],
        "回归": j["options"]["regression"],
        "完整集": 1,
    }[stage]
    ids = sorted(set(ids))
    g = h["gates"][stage] = dict(ids=ids, n=n, state="验证中", rows=[])
    if not ids:
        req(stage == "回归", "验证集不能为空")
        g["state"] = "无历史项"
        return True
    rows = run(j, h, stage, ids, h["delta"], n)
    req(
        len(rows) == len(ids) * n
        and all(sum(r["tid"] == i for r in rows) == n for i in ids)
        and all(r["score"] in (0, 1) for r in rows),
        "试验记录不完整",
    )
    g["rows"] = [dict(candidate=r) for r in rows]
    g["failed"] = sum(r["score"] != 1 for r in rows)
    threshold = j["options"].get("minFullPercent", 100) if stage == "完整集" else 100
    passed = len(rows) - g["failed"]
    ok = passed * 100 >= threshold * len(rows)
    g["state"] = "通过" if ok else "未通过"
    g["note"] = f"{passed}/{len(rows)} 通过，最低 {threshold}%"
    if not ok:
        h["feedback"] = stage + "未通过，失败 " + str(g["failed"]) + " 次"
    return ok


def narrate(j, payload):
    if j["calls"] >= j["options"]["calls"]:
        return "请求预算不足，已保留系统记录。"
    try:
        result = call(
            j,
            "report",
            '依据给出的客观记录写简洁中文 Markdown，说明问题、修改、验证、退出原因、遗留风险和建议；不得编造结果或更改结论。返回 {"markdown":"正文"}',
            payload,
        )
        req(
            isinstance(result["markdown"], str) and result["markdown"].strip(), "空报告"
        )
        return result["markdown"]
    except (RuntimeError, *BAD):
        return "报告模型未返回有效结果，已保留系统记录。"


def reports(j):
    saved = j.setdefault("reports", {})
    grouped = defaultdict(list)
    for x in j["issues"].values():
        grouped[x["group"]].append(x)
    for name, items in grouped.items():
        if name in saved or any(x["status"] == "待修复" for x in items):
            continue
        j["phase"] = "批次报告 · " + name
        runs = []
        for h in j["history"]:
            if h["group"] != name:
                continue
            runs.append(
                dict(
                    version=h["id"],
                    parent=h["parent"],
                    change=h["patch"],
                    reason=h["reason"],
                    state=h["state"],
                    feedback=h.get("feedback"),
                    reviews=h.get("reviews"),
                    gates={
                        k: dict(
                            state=g["state"],
                            note=g.get("note"),
                            total=len(g["rows"]),
                            failed=g.get("failed"),
                        )
                        for k, g in h["gates"].items()
                    },
                )
            )
        text = narrate(
            j,
            dict(
                issues=items,
                versions=runs,
                attempts=j.get("attempts", {}).get(name, []),
            ),
        )
        md = (
            "## "
            + name
            + " · "
            + items[0]["status"]
            + "\n\n题号 "
            + ", ".join(x["tid"] for x in items)
            + "\n\n"
            + text
        )
        for run_info in runs:
            md += (
                "\n\n- "
                + run_info["version"]
                + " "
                + run_info["state"]
                + " · "
                + "，".join(
                    f"{stage} {g['state']}（{g['total']} 次，失败 {g['failed'] or 0} 次）"
                    for stage, g in run_info["gates"].items()
                )
            )
        saved[name] = md
        folder = root(j) / "reports"
        folder.mkdir(exist_ok=True)
        (folder / (sha(name)[:16] + ".md")).write_text(md, encoding="utf8")
        checkpoint(j, "报告已保存 · " + name)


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
    closed = {k: x for k, x in j["issues"].items() if x["status"] == "误报已关闭"}
    if closed:
        j["phase"] = "重新分发未核实的误报"
        checkpoint(j, j["phase"])
        distribute(j, closed)
        checkpoint(j, "重新分发完成")
    exclude(j)
    if j.get("stage") == "analysis":
        j.update(phase="归因聚类完成", state="完成")
        commit(j, "分析结果已冻结，可创建独立修复实验")
        return
    j["state"] = "迭代中"
    checkpoint(j, "自动推进修复队列")
    while True:
        reports(j)
        if not groups(j):
            break
        ids = groups(j)[0]
        cards = {k: j["issues"][k] for k in ids}
        row = next(iter(cards.values()))
        owner = row["owner"]
        kind = {"题目": "tasks", "客服": "agent", "模拟用户": "framework"}[owner]
        old = [a for a in j["history"] if a["issues"] == ids]
        h = old[-1] if old and old[-1]["state"] in ("审查中", "验证中") else None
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
            except EndBatch as e:
                if old and str(e).startswith("新根因 · "):
                    old[-1]["new_root"] = str(e)
                handoff(j, ids, str(e))
                exclude(j)
                continue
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
                state="审查中" if j.get("stage") == "repair" else "验证中",
                gates={},
                attempt=len(attempts) + 1,
            )
            write(path / key / "candidate.json", h)
            note(path / key, row["group"], j["active"][kind], reason)
            attempts.append(key)
            j["history"].append(h)
            checkpoint(j, "候选已保存 " + key)
        if j.get("stage") == "repair":
            decision = review_candidate(j, h, cards)
            if decision != "通过":
                h["state"] = "已拒绝"
                h["feedback"] = (
                    "独立审查"
                    + decision
                    + " · "
                    + " / ".join(
                        r["advice"]
                        for r in h["reviews"].values()
                        if r["verdict"] != "通过"
                    )
                )
                if (
                    decision not in ("不通过", "存疑")
                    or len(j["attempts"][h["group"]]) >= j["options"]["limit"]
                ):
                    handoff(j, ids, h["feedback"])
                    exclude(j)
                checkpoint(j, h["feedback"])
                continue
        h["state"] = "验证中"
        stages = [("单点", [x["tid"] for x in cards.values()])]
        if kind != "tasks":
            stages.extend(
                [
                    ("回归", [x["tid"] for x in j["reg"].values()]),
                    ("完整集", j["selected"]),
                ]
            )
        for stage, tids in stages:
            if h["gates"].get(stage, {}).get("state") in ("通过", "无历史项"):
                continue
            j["phase"] = stage + "验证 · " + h["id"]
            for x in cards.values():
                j["cases"][x["tid"]]["status"] = stage + "验证中"
            checkpoint(j, j["phase"])
            if not gate(j, h, stage, tids):
                h["state"] = "已拒绝"
                if stage != "单点":
                    handoff(j, ids, h["feedback"] + "，保留父版本，停止本批")
                    exclude(j)
                checkpoint(j, h["feedback"])
                break
            checkpoint(j, stage + " · " + h["gates"][stage]["state"])
        else:
            for k, x in cards.items():
                x.update(status="已修复", version=h["id"])
                if kind != "tasks":
                    j["reg"][k] = dict(x)
                j["cases"][x["tid"]].update(version=h["id"], passed=True)
            j.update(active=h["version"], delta=h["delta"])
            h["state"] = "已接受"
            update_cases(j)
            checkpoint(j, "已采纳 " + h["id"])
    exclude(j)
    j["phase"] = "生成实验总结"
    solved = sum(c["status"] == "已解决" for c in j["cases"].values())
    j["summary_md"] = narrate(
        j,
        dict(
            reports=j["reports"],
            resolved=solved,
            total=len(j["cases"]),
            active=j["active"],
            trials=j["spent"],
        ),
    )
    j["phase"] = "自动队列结束"
    j["state"] = "完成" if solved == len(j["cases"]) else "带待办完成"
    commit(j, "结束 · 已解决 " + str(solved) + "/" + str(len(j["cases"])))


def review_candidate(j, h, cards):
    import task_audit as A

    owner = h["owner"]
    j["phase"] = "独立审查 · " + h["id"]
    reviews = h.setdefault("reviews", {})
    for x in cards.values():
        j["cases"][x["tid"]]["status"] = "独立审查中"
    checkpoint(j, j["phase"])
    for x in cards.values():
        tid = x["tid"]
        if tid in reviews:
            continue
        source = evidence(j, tid)
        task = source["task"]
        if owner == "题目":
            before, after = task, h["patch"][tid]
            instructions = A.prompt.replace(
                "原始失败和候选试验", "原始失败轨迹及修改差异"
            )
            dims = A.criteria
        else:
            before, after = j["delta"][owner], h["delta"][owner]
            dims = [
                "根因与修改逻辑",
                "泛化与硬编码",
                "政策与权限",
                "副作用与可执行性",
                "用户意图与交互",
            ]
            instructions = (
                "独立审查客服提示词，重点核对身份认证、订单归属、资金权限、执行前确认、转人工和过度拒绝。"
                if owner == "客服"
                else "独立审查模拟用户提示词，重点核对结束条件、已知未知信息、权限、触发条件、不得强迫用户让步、补造身份或泄露答案。"
            )
            instructions += '依据原始轨迹与修改前后差异审查每项，警惕特判、规避任务、放宽要求及奖励投机。测试通过不等于修改合理。证据不足判存疑。仅返回中文 JSON {"summary":"结论","checks":[{"dimension":"逐项照抄criteria","status":"通过或不通过或存疑","evidence":"具体消息或指令依据"}],"advice":"修订建议"}。'
        instructions += "候选还未验证，不需要候选轨迹，不得推测验证结果。本次仅审查目标根因及变更影响。对照before与after，判断能否解决issue、是否引入或加重其他问题、是否作弊、泄露答案、降低难度或违反业务约束。严禁主动增加用户偏好或从参考答案倒推偏好。原本存在且与目标及修改无关的问题只在额外顶层字段existing_issues中记录为字符串数组，无则[]。不得将这些问题写入checks或修订建议，不得据此判存疑或不通过。未受影响且无关联的维度标通过并说明对比依据。若目标根因未解决或变更导致风险，必须指出与改动的关联；存疑或不通过均需给出证据和可执行的修订建议。"
        data = dict(
            criteria=dims,
            owner=owner,
            policy=policy(j),
            original=task,
            before=before,
            after=after,
            reason=h["reason"],
            issue=x["reason"],
            source_trials=source["trials"],
        )
        if owner != "题目":
            b = src(j) / "base"
            data["base_instructions"] = (
                read(b / "versions/user/settings.json")
                if owner == "模拟用户"
                else read(b / "agent_version/version.json").get("instructions", "")
            )
        for retry in range(3):
            try:
                response = call(
                    j, "audit", instructions + "每项证据控制在100字内。", data
                )
                result = A.validate(response, dims)
                notes = response.get("existing_issues", [])
                if not isinstance(notes, list) or not all(
                    isinstance(v, str) and v.strip() for v in notes
                ):
                    raise ValueError("既有问题记录应为字符串数组")
                result["existing_issues"] = notes
                break
            except (RuntimeError, *BAD) as exc:
                checkpoint(j, "审查请求或结构异常 · " + str(exc)[:140])
        else:
            result = dict(
                verdict="审查异常",
                advice="独立审查三轮无有效结果，保留父版本并转人工",
                checks=[],
                summary="缺少有效意见",
            )
        reviews[tid] = dict(
            result, model=j["options"]["models"]["audit"], at=time.time()
        )
        checkpoint(j, "审查 #" + tid + " · " + result["verdict"])
    return max(
        (r["verdict"] for r in reviews.values()),
        key=["通过", "不通过", "存疑", "审查异常"].index,
    )
