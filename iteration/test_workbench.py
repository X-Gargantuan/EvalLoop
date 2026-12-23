"""Offline contracts. No API keys, paid trials or production writes."""

import unittest, tempfile, os, sys
from unittest.mock import patch
from pathlib import Path
import ledger as L
import validation as V
import specialists as S
import workbench as W


def card(owner="客服", name="属性"):
    return dict(
        owner=owner,
        category=name,
        component="商品",
        reason="缺失",
        evidence=[dict(trial=1, message=0, primary=True)],
        card=dict(trigger="选商品", expected="检查全部", forbidden="忽略属性"),
        risk="normal",
        confidence="high",
        kind="instruction",
    )


class TestFlow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        r = Path(tmp.name)
        for mod in (L, V, S, W):
            p = patch.multiple(
                mod, ROOT=r, PACK=r / "pack", JOBS=r / "jobs", DB=r / "test.sqlite"
            )
            p.start()
            self.addCleanup(p.stop)
        L.PACK.mkdir()
        self.origin = r / "runs" / ("a" * 32)
        self.manifest = self.source()
        self.job = L.new(
            dict(
                source=self.manifest["id"],
                selected=["0"],
                name="dry",
                badcase_ids=["1", "2", "3", "4"],
                repeat=1,
                regression=1,
                holdout=1,
                extra=0,
            )
        )
        L.commit(self.job, "test")

    def source(self):
        p = self.origin
        ids = [str(i) for i in range(6)]
        L.write(
            p / "config.json",
            dict(
                name="offline", domain="retail", language="en", task_ids=ids, trials=3
            ),
        )
        L.write(
            p / "tasks.json",
            [
                dict(
                    id=k,
                    task=dict(
                        user_scenario=dict(
                            instructions=dict(
                                reason_for_call="SECRET" if k == "0" else "换货"
                            )
                        )
                    ),
                )
                for k in ids
            ],
        )
        for f in (
            "agent_version/version",
            "framework",
            "runtime",
            "versions",
            "finished",
            "versions/user/settings",
        ):
            L.write(p / (f + ".json"), {})
        (p / "runtime").mkdir()
        (p / "agent_version/policies/en").mkdir(parents=True)
        (p / "agent_version/policies/en/retail.md").write_text("policy")
        for t, scores in enumerate(["111", "110", "100", "000", "10", "11"]):
            for i, v in enumerate(scores):
                L.write(
                    p / f"{t}__{i}.result.json",
                    dict(
                        task_id=str(t),
                        trial=i,
                        reward_info=dict(reward=int(v)),
                        messages=[dict(role="user", content="test")],
                    ),
                )
        return L.ingest("s2_" + p.name)

    def test_subset(self):
        def create(ids):
            return L.new(
                dict(
                    source=self.job["source"],
                    name="subset",
                    selected=["0"],
                    badcase_ids=ids,
                )
            )

        for ids in ([], ["0"], ["5"], ["1", "foreign"], None, "1"):
            with self.assertRaises(ValueError):
                create(ids)
        a, b = create(["1", "1"]), create(["1", "3"])
        self.assertEqual(list(a["cases"]), ["1"])
        self.assertEqual(len(list(L.case_results(a))), 3)
        self.assertEqual(len(list(L.case_results(b))), 6)
        with self.assertRaises(ValueError):
            S.evidence(a, "3")
        for j in (a, b):
            for name in (
                "candidates/agent-v1.0.1",
                "candidates/framework-v1.0.1",
                "validation",
            ):
                L.write(L.root(j) / name, j["id"])
            L.commit(j, "create")
        a["active"]["agent"] = "changed"
        L.commit(a, "change")
        self.assertEqual(L.fetch(b["id"])["active"], a["baseline"])
        for j in (a, b):
            for name in (
                "candidates/agent-v1.0.1",
                "candidates/framework-v1.0.1",
                "validation",
            ):
                self.assertEqual(L.read(L.root(j) / name), j["id"])

    def test_pipeline(self):
        import automatic as A

        j = self.job
        j.update(flow=3, cases={k: j["cases"][k] for k in ("1", "4")})

        def ask(j, role, instructions, payload, *args):
            self.assertNotIn("SECRET", L.encode(payload))
            if role == "diagnosis":
                items = [dict(card(), suggestion="fix")]
                if len(payload["trials"]) == 3:
                    items[0]["evidence"][0]["trial"] = 2
                    items.append(
                        dict(
                            card("评分"),
                            kind="code",
                            suggestion="check",
                            evidence=[dict(trial=2, message=0, primary=False)],
                        )
                    )
                return dict(issues=items)
            if role == "clustering":
                return dict(
                    groups=[
                        dict(
                            ids=[
                                k
                                for k, x in payload["issues"].items()
                                if x["owner"] == owner
                            ],
                            name=owner,
                            why="ok",
                            route="自动修复",
                            card=card()["card"],
                        )
                        for owner in ("客服", "评分")
                    ]
                )
            if role == "repair":
                return dict(plan="plan", patch="Check availability.")
            raise AssertionError(role)

        def check(j, v, cards, prior=None):
            v["assessment"] = dict(
                cards={k: dict(verdict="FIXED") for k in cards},
                other_known=False,
                new_regression=False,
                sim_ok=True,
            )
            return v["assessment"]

        def run(j, h, stage, ids, *a):
            self.assertNotIn("1", ids)
            return [dict(tid=k, score=1, run="mock", key=k) for k in ids]

        with patch.object(A, "call", ask), patch.object(S, "call", ask), patch.object(
            V, "run", run
        ), patch.object(V, "assess", check), patch.object(
            V, "load_trace", return_value={"messages": []}
        ):
            A.pipeline(j)
        self.assertEqual(j["cases"]["1"]["status"], "已上报人工")
        self.assertEqual(j["cases"]["4"]["status"], "已解决")
        self.assertEqual(len(j["history"]), 1)
        self.assertEqual(j["history"][0]["state"], "已接受")
        self.assertTrue(W.report(j))

    def test_task_snapshot(self):
        import automatic as A

        j = self.job
        x = dict(card("题目"), id="a", tid="4", status="待修复", group="B1", depends=[])
        j.update(flow=3, queued=True, issues={"a": x}, cases={"4": j["cases"]["4"]})
        task = dict(
            id="4", user_scenario=dict(instructions=dict(reason_for_call="修订"))
        )
        with patch.object(
            A, "task_patch", return_value=({"4": task}, "ok", {})
        ), patch.object(A, "run", return_value=[dict(tid="4", score=1)]), patch.object(
            A, "load_trace", return_value={}
        ), patch.object(
            A, "call", return_value=dict(valid=True, reason="ok")
        ):
            A.pipeline(j)
        self.assertEqual(j["active"]["tasks"], "dataset-v1.0.1")
        self.assertFalse(j["reg"])
        self.assertEqual(list(j["history"][0]["gates"]), ["单点"])
        self.assertTrue(W.report(j))
        self.assertEqual(L.seal(L.src(j)), L.read(L.src(j) / "seal.json"))

    def test_candidate_only(self):
        import single_root as F, automatic as A
        from unittest.mock import patch

        for mode in ("retry", "new_root", "回归", "完整集"):
            with self.subTest(mode=mode):
                obj = L.new(
                    dict(
                        flow=4,
                        source=self.job["source"],
                        selected=["0"],
                        badcase_ids=["4"],
                        token="newtest" + mode.encode().hex(),
                        name="auto",
                        repeat=1,
                        regression=1,
                        limit=3,
                    )
                )
                j = obj
                j["flow"] = 4
                L.commit(j, "legacy")
                base = dict(j["active"])
                if mode == "回归":
                    j["reg"] = {"x": {"tid": "2"}}
                stages = []

                def ask(j, role, ins, data, *args):
                    if role == "diagnosis":
                        return dict(
                            owner="客服",
                            category="x",
                            reason="r",
                            suggestion="s",
                            kind="instruction",
                            component="count",
                            evidence=[dict(trial=1, message=0)],
                        )
                    if role == "clustering":
                        return dict(
                            groups=[
                                dict(
                                    ids=list(data["issues"]),
                                    name="group",
                                    route="自动修复",
                                    why="why",
                                )
                            ]
                        )
                    if role == "repair":
                        if data.get("failed_trials") and mode == "new_root":
                            return dict(decision="new_root", reason="different")
                        return dict(
                            plan="count",
                            patch="Count stock." + str(len(j["history"])),
                            decision=(
                                "same_root" if data.get("failed_trials") else "repair"
                            ),
                            reason="same",
                        )
                    self.assertEqual(role, "report")
                    return {"markdown": "ok"}

                def run(j, h, stage, ids, delta, n):
                    self.assertTrue(delta["客服"])
                    stages.append(stage)
                    fail = stage == mode or (
                        len(stages) == 1 and mode in ("retry", "new_root")
                    )
                    return [
                        dict(tid=k, trial=i, run="offline", key=k, score=int(not fail))
                        for k in ids
                        for i in range(n)
                    ]

                with patch.object(F, "call", ask), patch.object(
                    A, "call", ask
                ), patch.object(S, "call", ask), patch.object(
                    S, "load_failed", return_value={"messages": []}
                ), patch.object(
                    F, "run", run
                ):
                    F.pipeline(j)
                self.assertEqual(
                    stages,
                    {
                        "retry": ["单点", "单点", "完整集"],
                        "new_root": ["单点"],
                        "回归": ["单点", "回归"],
                        "完整集": ["单点", "完整集"],
                    }[mode],
                )
                self.assertEqual(base == j["active"], mode != "retry")
                self.assertEqual(len(j["reports"]), 1)
                self.assertEqual(len(L.findings(j)["roots"]), int(mode == "new_root"))
                self.assertEqual(len(L.findings(j)["suite"]), int(mode == "完整集"))
                self.assertIn("ok", W.report(j))

    def test_analysis_reuse(self):
        import single_root as F, automatic as A
        from unittest.mock import patch

        for mode in ("通过", "存疑", "不通过", "异常", "持续存疑"):
            with self.subTest(mode=mode):
                obj = W.operation(
                    dict(
                        action="create",
                        stage="analysis",
                        source=self.job["source"],
                        selected=["0"],
                        badcase_ids=["4"],
                        token="newtest" + mode.encode().hex(),
                        name="auto",
                        repeat=1,
                        regression=1,
                        limit=3,
                    )
                )
                j = L.fetch(obj["id"])
                base = dict(j["active"])
                if mode == "回归":
                    j["reg"] = {"x": {"tid": "2"}}
                stages = []

                def ask(j, role, ins, data, *args):
                    if role == "diagnosis":
                        return dict(
                            owner="客服",
                            category="x",
                            reason="r",
                            suggestion="s",
                            kind="instruction",
                            component="count",
                            evidence=[dict(trial=1, message=0)],
                        )
                    if role == "clustering":
                        return dict(
                            groups=[
                                dict(
                                    ids=list(data["issues"]),
                                    name="group",
                                    route="自动修复",
                                    why="why",
                                )
                            ]
                        )
                    if role == "repair":
                        if j["history"] and mode in ("不通过", "存疑", "持续存疑"):
                            self.assertNotIn(
                                "existing_issues", data["review_feedback"]["4"]
                            )
                            self.assertEqual(
                                data["previous_patch"], j["history"][0]["patch"]
                            )
                            self.assertEqual(
                                data["review_feedback"]["4"]["advice"], "fix"
                            )
                            self.assertEqual(
                                data["review_feedback"]["4"]["checks"][0]["evidence"],
                                "example",
                            )
                        if data.get("failed_trials") and mode == "new_root":
                            return dict(decision="new_root", reason="different")
                        return dict(
                            plan="count",
                            patch="Count stock." + str(len(j["history"])),
                            decision=(
                                "same_root" if data.get("failed_trials") else "repair"
                            ),
                            reason="same",
                        )
                    if role == "audit":
                        self.assertFalse(j["history"][-1]["gates"])
                        self.assertNotIn("candidate_trials", data)
                        if mode == "异常":
                            return {}
                        verdict = (
                            "存疑"
                            if mode == "持续存疑"
                            else "通过" if len(j["history"]) > 1 else mode
                        )
                        return dict(
                            summary="ok",
                            existing_issues=["无关旧问题"],
                            advice="fix",
                            checks=[
                                dict(dimension=k, status=verdict, evidence="example")
                                for k in data["criteria"]
                            ],
                        )
                    self.assertEqual(role, "report")
                    return {"markdown": "ok"}

                def run(j, h, stage, ids, delta, n):
                    self.assertEqual(h["reviews"]["4"]["verdict"], "通过")
                    self.assertTrue(delta["客服"])
                    stages.append(stage)
                    fail = stage == mode or (
                        len(stages) == 1 and mode in ("retry", "new_root")
                    )
                    return [
                        dict(tid=k, trial=i, run="offline", key=k, score=int(not fail))
                        for k in ids
                        for i in range(n)
                    ]

                with patch.object(F, "call", ask), patch.object(
                    A, "call", ask
                ), patch.object(S, "call", ask), patch.object(
                    S, "load_failed", return_value={"messages": []}
                ), patch.object(
                    F, "run", run
                ):
                    F.pipeline(j)
                    self.assertFalse(j["history"])
                    self.assertTrue(L.can_reuse(j))
                    self.assertFalse(j["selected"])
                    source = j
                    args = dict(
                        action="create",
                        stage="repair",
                        analysis_id=j["id"],
                        token="r" + mode.encode().hex(),
                        name="review",
                        selected=["0"],
                        limit=2,
                    )
                    j = L.fetch(W.operation(args)["id"])
                    with patch.object(F, "load_trace", return_value={}):
                        F.pipeline(j)
                    self.assertEqual(j["active"] == base, mode in ("持续存疑", "异常"))
                    self.assertEqual(
                        len(j["history"]),
                        2 if mode in ("不通过", "存疑", "持续存疑") else 1,
                    )
                    if mode != "异常":
                        self.assertIn("无关旧问题", W.report(j))
                    if mode == "持续存疑":
                        self.assertFalse(stages)
                        self.assertEqual(j["cases"]["4"]["status"], "已上报人工")
                    self.assertIn("独立审查", W.report(j))
                    self.assertEqual(L.fetch(source["id"])["history"], [])
                    args["token"] += "x"
                    other = L.fetch(W.operation(args)["id"])
                    self.assertEqual(other["active"], base)
                    self.assertEqual(other["analysis_hash"], j["analysis_hash"])
                    self.assertEqual(other["history"], [])

    def test_min_full_rate(self):
        import single_root as F

        for count, fail, threshold, accepted in [
            (20, 1, 95, True),
            (20, 2, 95, False),
            (19, 1, 95, False),
            (20, 1, 100, False),
        ]:
            ids = list(map(str, range(count)))
            rows = [dict(tid=k, score=int(int(k) >= fail)) for k in ids]
            h = dict(
                id="v",
                version={},
                issues=[],
                delta={},
                gates={},
                group="test",
                state="已接受" if accepted else "已拒绝",
            )
            j = dict(
                options=L.config(dict(flow=4, minFullPercent=threshold)), history=[h]
            )
            with patch.object(F, "run", return_value=rows):
                self.assertEqual(F.gate(j, h, "完整集", ids), accepted)
                self.assertEqual(len(L.findings(j)["suite"]), fail)
        for value in [0, 101, True, 95.5]:
            with self.assertRaises(ValueError):
                L.config(dict(flow=4, minFullPercent=value))

    def test_fault_location(self):
        import single_root as F

        for loc, owner in [
            ("reference", "题目"),
            ("scenario", "题目"),
            ("rubric", "题目"),
            ("comparator", "评分"),
            ("judge", "评分"),
        ]:
            x = dict(
                owner="评分",
                category="x",
                component="x",
                kind="code",
                reason="test",
                suggestion="s",
                fault_location=loc,
                fault_evidence="字段不一致",
                evidence=[dict(trial=1, message=0)],
            )
            with patch.object(F, "call", return_value=x):
                self.assertEqual(F.diagnose_one(self.job, "4")[0]["owner"], owner)

    def test_resume_closed_dispatch(self):
        import automatic as A

        x = dict(
            id="a",
            tid="4",
            owner="客服",
            status="误报已关闭",
            kind="instruction",
            group="B1",
            why="客服回答错误",
        )
        j = dict(
            flow=4,
            issues={"a": x},
            cases={"4": {}},
            reports={"B1": "旧报告"},
            batch_plan=[["existing"]],
        )

        def decision(route):
            return dict(
                groups=[dict(ids=["a"], route=route, name="count", why="修订计数要求")]
            )

        with patch.object(
            A, "call", side_effect=[decision("误报"), decision("自动修复")]
        ):
            A.distribute(j, {"a": x})
        self.assertEqual(j["batch_plan"], [["existing"], ["a"]])
        self.assertEqual(x["status"], "待修复")
        self.assertEqual(j["prior_routes"]["a"]["report"], "旧报告")
        self.assertFalse(j["reports"])

    def test_independent_audit(self):
        import task_audit as A

        j = self.job
        j["state"] = "带待办完成"
        j["history"] = [
            dict(
                id="dataset-v1.0.1",
                parent=j["active"],
                state="已接受",
                patch={"4": {"id": "4", "note": "edit"}},
                group="B1",
                reason="clarify",
                owner="题目",
                gates={},
            )
        ]
        original = L.encode(j)
        rows = A.listing(j)["rows"]
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["changes"])
        with self.assertRaises(ValueError):
            A.start(j, ["invalid"])
        checks = [dict(dimension=d, status="通过", evidence="test") for d in A.criteria]
        checks[0]["status"] = "存疑"
        result = dict(summary="summary", checks=checks, advice="review")
        with patch.object(A, "infer", return_value=(L.encode(result), "stop", 42)):
            A.process(j, rows)
        checks[1]["status"] = "不通过"
        self.assertEqual(A.validate(result)["verdict"], "不通过")
        with patch.object(A, "infer", return_value=("{}", "length", 10)):
            A.process(j, rows)
        reviews = A.listing(j)["rows"][0]["reviews"]
        self.assertEqual(reviews[0]["verdict"], "存疑")
        self.assertIn("error", reviews[1])
        self.assertEqual(original, L.encode(j))

    def test_import(self):
        m = self.manifest
        self.assertEqual([len(m[k]) for k in ("good", "bad", "unknown")], [1, 4, 1])
        self.assertEqual(len(S.evidence(self.job, "1")["trials"]), 3)
        with self.assertRaises(ValueError):
            S.evidence(self.job, "0")
        self.assertEqual(L.seal(L.src(self.job)), L.read(L.src(self.job) / "seal.json"))
        self.assertFalse((self.origin / "seal.json").exists())

    def test_claims(self):
        a, b = card(), card(name="确认")
        b["evidence"][0]["primary"] = False
        ev = S.evidence(self.job, "4")
        self.assertEqual(len(S.check_issues(self.job, "4", dict(issues=[a, b]), ev)), 2)
        b["evidence"][0]["message"] = 23
        with self.assertRaises(ValueError):
            S.check_issues(self.job, "4", dict(issues=[a, b]), ev)

    def test_stop_scoring(self):
        a = card("评分")
        a["evidence"][0]["trial"] = 2
        with patch.object(S, "call", return_value=dict(issues=[a])):
            S.analyze(self.job)
        self.assertEqual(L.fetch(self.job["id"])["state"], "评分暂停")

    def test_threshold(self):
        self.assertTrue(
            V.within(
                dict(rate=0.98, stable=0.95),
                dict(rate=1, stable=1),
                self.job["options"],
            )
        )
        self.assertFalse(
            V.within(
                dict(rate=0.979, stable=0.95),
                dict(rate=1, stable=1),
                self.job["options"],
            )
        )

    def test_gate(self):
        j = self.job
        j["cases"] = {"4": j["cases"]["4"]}

        def ask(j, role, instructions, payload, *args):
            self.assertNotIn("SECRET", L.encode(payload))
            if role == "diagnosis":
                a, b = card(), card(name="用户条件")
                b["owner"] = "模拟用户"
                b["evidence"][0]["primary"] = False
                return dict(issues=[a, b])
            if role == "clustering":
                return dict(
                    groups=[
                        dict(name=x["category"], ids=[k]) for k, x in payload.items()
                    ]
                )
            if role == "review":
                return dict(decision="approve", reason="ok")
            if role == "repair":
                return dict(
                    plan="rules",
                    abstain=False,
                    patch=payload["issues"][0]["reason"] + str(len(j["history"])),
                )
            raise AssertionError(role)

        def run(j, h, stage, ids, delta, n, offset=0):
            return [
                dict(
                    tid=k,
                    score=int(k == "0" or h["owner"] == "客服"),
                    key=k,
                    run="offline",
                )
                for k in ids
            ]

        def check(j, v, cards, prior=None):
            a = dict(
                cards={
                    k: dict(verdict="FIXED" if prior else "REPRODUCED") for k in cards
                },
                other_known=True,
                new_regression=False,
                sim_ok=True,
            )
            v["assessment"] = a
            return a

        with patch.object(V, "load_trace", return_value={"messages": []}), patch.object(
            S, "call", ask
        ), patch.object(V, "run", run), patch.object(V, "assess", check):
            S.analyze(j)
            V.optimize(j)
        self.assertEqual([h["owner"] for h in j["history"]], ["模拟用户", "客服"])
        self.assertEqual(len(j["reg"]), 2)
        self.assertEqual(len(j["history"][1]["gates"]["回归"]["rows"]), 1)
        self.assertEqual(j["cases"]["4"]["status"], "已解决")
        self.assertEqual(
            j["history"][0]["gates"]["单点"]["rows"][0]["candidate"]["score"], 0
        )
        self.assertIn("专项修复 2/2", W.report(j))

    def test_telecom_airline(self):
        for name in ("airline", "telecom"):
            j = self.job
            t = {
                "trial": 1,
                "score": {
                    "reward": 0,
                    "reward_basis": (
                        ["COMMUNICATE"]
                        if name == "airline"
                        else ["ENV_ASSERTION", "ACTION"]
                    ),
                },
                "messages": [{"role": "user", "content": "test"}],
            }
            rows = S.check_issues(j, "4", dict(issues=[card()]), dict(trials=[t]))
            self.assertEqual(len(rows), 1)
            self.assertEqual(
                V.trace(dict(messages=t["messages"], reward_info=t["score"]))["score"],
                t["score"],
            )

    def test_unknown_trigger_and_history(self):
        j = self.job
        i = card()
        i.update(tid="4", id="x")

        def run(j, h, stage, ids, delta, n, offset=0):
            return [dict(tid=k, score=1, key=k, run="offline") for k in ids]

        h = dict(owner="客服", delta=j["delta"], gates={})
        for verdict in ("BLOCKED", "UNCERTAIN", "NOT_TRIGGERED", "REPRODUCED", "FIXED"):

            def check(j, v, cards, prior=None):
                a = dict(
                    cards={"x": dict(verdict=verdict, reason="test")},
                    other_known=False,
                    new_regression=False,
                    sim_ok=True,
                )
                v["assessment"] = a
                return a

            with patch.object(V, "run", run), patch.object(V, "assess", check):
                self.assertEqual(V.validate(j, h, "回归", {"x": i}), verdict == "FIXED")
                self.assertFalse(V.validate(j, h, "单点", {"x": i}))

    def test_budget_and_membership(self):
        j = self.job
        with self.assertRaises(ValueError):
            L.new(dict(source=j["source"], selected=["1"], name="not eligible"))
        j["options"]["trials"] = 1
        with self.assertRaises(V.Stop):
            V.run(j, {}, "单点", ["1", "2"], j["delta"], 1)
        self.assertEqual(L.fetch(j["id"])["state"], "预算暂停")
        self.assertEqual(j["spent"], 0)

    def test_abstain(self):
        j = self.job
        j["issues"] = {
            "x": dict(card(), id="x", tid="1", status="待修复", group="g", depends=[])
        }
        with patch.object(V, "propose", side_effect=ValueError("不可自动处理")):
            V.optimize(j)
        self.assertEqual(j["issues"]["x"]["status"], "待人工")
        self.assertEqual(j["history"], [])
        self.assertEqual(j["active"], j["baseline"])

    def test_skip_and_restore(self):
        j = self.job
        j["issues"] = {
            k: dict(card(), tid="1", id=k, group="g", depends=[], status="待修复")
            for k in ("a", "b")
        }
        L.commit(j, "cases")

        def act(action):
            W.operation(
                dict(
                    id=j["id"],
                    action=action,
                    token=action,
                    key="a",
                    rev=L.fetch(j["id"])["rev"],
                )
            )
            return L.fetch(j["id"])

        state = act("skip")
        self.assertEqual(S.groups(state), [["b"]])
        self.assertEqual(state["issues"]["a"]["status"], "已搁置")
        self.assertNotIn("a", state["reg"])
        self.assertEqual(state["cases"]["1"]["done"], 0)
        self.assertEqual(len(S.groups(act("restore"))[0]), 2)

    def test_cannot_skip_judge(self):
        j = self.job
        j["state"] = "评分暂停"
        j["issues"] = {"a": dict(card("评分"), id="a", tid="1", status="待人工")}
        L.commit(j, "scoring")
        with self.assertRaises(ValueError):
            W.operation(
                dict(id=j["id"], action="skip", token="deny", key="a", rev=j["rev"])
            )
        self.assertEqual(L.fetch(j["id"])["state"], "评分暂停")

    def test_tool_report_only(self):
        j = self.job
        x = card()
        x.update(kind="code", component="modify_pending_order_items")
        row = S.check_issues(j, "4", dict(issues=[x]), S.evidence(j, "4"))[0]
        self.assertEqual(row["status"], "待人工")
        j["issues"] = {"x": dict(row, id="x", status="待修复", group="test")}
        with patch.object(
            V, "propose", side_effect=AssertionError("must not patch tools")
        ):
            V.optimize(j)
        self.assertEqual(j["issues"]["x"]["status"], "待人工")
        self.assertFalse(j["history"])

    def test_required_and_delete(self):
        j = self.job
        with self.assertRaises(ValueError):
            L.new(dict(source=j["source"], name="bad", selected=[], badcase_ids=["1"]))
        j["selected"] = []
        L.commit(j, "legacy")
        d = dict(id=j["id"], token="test1", rev=j["rev"])
        for action in ("analyze", "optimize"):
            with self.assertRaises(ValueError):
                W.operation(dict(d, action=action))
        with patch.object(W, "busy", return_value=True):
            with self.assertRaises(ValueError):
                W.operation(dict(d, action="delete"))
        W.operation(dict(d, action="delete"))
        self.assertFalse(L.listing())
        with self.assertRaises(ValueError):
            L.fetch(j["id"])
        self.assertTrue(L.meta(j["source"]))

    def test_revision_and_pause(self):
        j = self.job
        W.operation(dict(id=j["id"], token="pause", action="pause"))
        with self.assertRaises(L.Conflict):
            L.commit(j, "bad")
        self.assertEqual(L.fetch(j["id"])["state"], "暂停")


if __name__ == "__main__":
    unittest.main()
