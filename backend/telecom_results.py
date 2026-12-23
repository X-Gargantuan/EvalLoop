from tool_analytics import analyze as tools
from collections import Counter


def analyze(runs, errors, events, terminal):
    tests = []
    actions = []
    for r in runs:
        score = r.get("reward_info") or {}
        basis = score.get("reward_basis") or []
        ref = dict(key=r["key"], task_id=r["task_id"], trial=r.get("trial",0))
        if "ENV_ASSERTION" in basis:
            for c in score.get("env_assertions") or []:
                a = c["env_assertion"]
                tests.append(
                    dict(
                        **ref,
                        name=a["func_name"],
                        side=a["env_type"],
                        expected=a.get("arguments"),
                        target=a.get("assert_value"),
                        message=a.get("message"),
                        met=c["met"]
                    )
                )
        if "ACTION" in basis:
            for c in score.get("action_checks") or []:
                a = c["action"]
                actions.append(
                    dict(
                        **ref,
                        name=a["name"],
                        side=a.get("requestor", "assistant"),
                        expected=a.get("arguments"),
                        met=c["action_match"]
                    )
                )
    failures = Counter(t["name"] for t in tests if not t["met"])
    return dict(
        tests=tests,
        actions=actions,
        frequent=failures.most_common(),
        user_tools=tools(runs, errors, events, terminal, actor="user"),
    )
