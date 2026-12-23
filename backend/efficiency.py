"""Versioned execution metrics. Never changes upstream rewards or calls a judge."""
import math
import re

VERSION = "execution-v1"


def priced_usage(usage, price):
    report = tokens(usage)
    if report is None or not price:
        return None
    cached = report["cached"]
    if price.get("cached_input") is not None:
        if cached is None:
            return None
        input_cost = (report["input"] - cached) * price["input"] + cached * price["cached_input"]
    else:
        input_cost = report["input"] * price["input"]
    return (input_cost + report["output"] * price["output"]) / 1_000_000


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def tokens(usage):
    if not isinstance(usage, dict):
        return None
    inp = usage.get("prompt_tokens", usage.get("input_tokens"))
    out = usage.get("completion_tokens", usage.get("output_tokens"))
    if not number(inp) or not number(out):
        return None
    details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
    cached = details.get("cached_tokens", usage.get("prompt_cache_hit_tokens"))
    return dict(input=inp, output=out, total=inp + out, cached=cached if number(cached) else None)


def effective_feedback(text):
    """Auditable heuristic: exclude greetings and acknowledgement-only messages."""
    if not isinstance(text, str) or not text.strip() or "###STOP###" in text:
        return False
    text = text.strip()
    return not re.fullmatch(
        r"(?:您好|你好|好的|好|收到|明白|了解|请稍等|稍等|正在处理|正在查询|我来帮您处理|"
        r"hello|hi|okay|ok|understood|please wait|one moment|working on it|sure)"
        r"[\s!！。，,.…]*", text, re.I)


def elapsed(start, end):
    if not start or not end:
        return None
    # Use monotonic timestamps within the worker, wall clock for legacy events.
    field = "monotonic" if number(start.get("monotonic")) and number(end.get("monotonic")) else "timestamp"
    if number(start.get(field)) and number(end.get(field)):
        return max(0, end[field] - start[field])
    return None


def outcome(run, error=None):
    reason = str((run or {}).get("termination_reason", "")).lower()
    if "timeout" in reason or "max_steps" in reason:
        return "timeout"
    if error or any(x in reason for x in ("error", "too_many_errors")):
        return "error"
    reward = (run or {}).get("reward_info") or {}
    if number(reward.get("reward")):
        return "success" if abs(reward["reward"] - 1) < 1e-6 else "failure"
    return "unscored" if run else "running"


def role_of(event):
    if event.get("phase") == "scoring":
        return "judge"
    name = event.get("payload", {}).get("role") or ""
    return "user" if "user_simulator" in name else "agent"


def trial_metrics(run=None, events=(), error=None):
    run = run or {}
    events = sorted(events, key=lambda e: e.get("seq", 0))
    start = next((e for e in events if e["type"] == "trial_started"), None)
    finish = next((e for e in reversed(events) if e["type"] in ("trial_finished", "trial_failed")), None)
    end = next((e for e in events if e["type"] == "scoring_started"), finish)
    messages = run.get("messages") or []
    interaction = [e for e in events if e.get("phase") != "scoring"]
    live = [e["payload"].get("message") or {} for e in interaction if e["type"] == "model_call_finished"]
    turns_messages = messages or live
    # Consecutive assistant messages / tool loops are one reply to a user utterance.
    pending_user = False
    rounds = 0
    for msg in turns_messages:
        if msg.get("role") == "user" and msg.get("content") and "###STOP###" not in str(msg["content"]):
            pending_user = True
        elif msg.get("role") == "assistant" and msg.get("content") and not msg.get("tool_calls"):
            if pending_user:
                rounds += 1
                pending_user = False
    first = next((e for e in interaction if e["type"] == "model_call_finished"
                  and (e["payload"].get("message") or {}).get("role") == "assistant"
                  and not (e["payload"].get("message") or {}).get("tool_calls")
                  and effective_feedback((e["payload"].get("message") or {}).get("content"))), None)
    first_message = first["payload"]["message"] if first else None
    groups = {}
    model_starts = [e for e in events if e["type"] == "model_call_started"]
    for role in ("agent", "user", "judge"):
        starts = [e for e in model_starts if role_of(e) == role]
        ids = {e["payload"]["call_id"] for e in starts}
        http_starts = [e for e in events if e["type"] == "model_request_started" and e["payload"]["call_id"] in ids]
        http_ends = [e for e in events if e["type"] in ("model_request_finished", "model_request_failed") and e["payload"]["call_id"] in ids]
        replies = [e for e in events if e["type"] == "model_call_finished" and e["payload"]["call_id"] in ids]
        failures = [e for e in events if e["type"] == "model_call_failed" and e["payload"]["call_id"] in ids]
        requests = http_ends if http_starts else replies
        reports = [tokens(e["payload"].get("usage") if http_starts else (e["payload"].get("message") or {}).get("usage")) for e in requests]
        known = [u for u in reports if u is not None]
        costs = [e["payload"].get("cost") if http_starts else (e["payload"].get("message") or {}).get("cost") for e in requests]
        if not http_starts:
            costs = [None if cost == 0 and (report is None or report["total"] > 0) else cost for cost,report in zip(costs,reports)]
        cost_known = [c for c in costs if number(c)]
        retries = sum(max(0, sum(e["payload"]["call_id"] == cid for e in http_starts) - 1) for cid in ids) if http_starts else None
        groups[role] = dict(logical_calls=len(starts) if start else None,
            requests=len(http_starts) if http_starts else None, retries=retries,
            failed_calls=len(failures) if start else None,
            input_tokens=sum(u["input"] for u in known) if known else None,
            output_tokens=sum(u["output"] for u in known) if known else None,
            total_tokens=sum(u["total"] for u in known) if known else None,
            cached_tokens=sum(u["cached"] for u in known) if known and all(u["cached"] is not None for u in known) else None,
            usage_known=len(known), usage_expected=len(http_starts) if http_starts else len(starts),
            cost_usd=sum(cost_known) if cost_known else None,
            cost_known=len(cost_known), cost_expected=len(http_starts) if http_starts else len(starts),
            duration_s=sum(e["payload"].get("duration_ms", 0) / 1000 for e in replies))
    # Historical result files can retain per-message usage/cost, but no retry coverage.
    if not start:
        for role, msg_role in (("agent", "assistant"), ("user", "user")):
            msgs = [m for m in messages if m.get("role") == msg_role]
            known = [u for m in msgs if (u := tokens(m.get("usage"))) is not None]
            # Upstream returns zero when the model price lookup fails. A zero
            # estimate with nonzero usage has no evidence of a genuinely free call.
            costs = [m["cost"] for m in msgs if number(m.get("cost")) and (m["cost"] > 0 or (tokens(m.get("usage")) or {}).get("total") == 0)]
            groups[role].update(
                input_tokens=sum(u["input"] for u in known) if known else None,
                output_tokens=sum(u["output"] for u in known) if known else None,
                total_tokens=sum(u["total"] for u in known) if known else None,
                usage_known=len(known), usage_expected=len(msgs),
                cost_usd=sum(costs) if costs else None, cost_known=len(costs), cost_expected=len(msgs),
                duration_s=None)
    tools = [e for e in interaction if e["type"] == "tool_call_started" and e["payload"].get("call", {}).get("requestor", "assistant") == "assistant"]
    tool_results = [e for e in interaction if e["type"] == "tool_call_finished"]
    tool_retries = sum(bool(e["payload"].get("retry")) for e in tools) if start else None
    replay = any(e["payload"].get("replay") for e in model_starts)
    duration = elapsed(start, end)
    legacy_duration = run.get("duration") if number(run.get("duration")) else None
    costs = [g["cost_usd"] for g in groups.values() if number(g["cost_usd"])]
    expected = sum(g["cost_expected"] for g in groups.values())
    known_count = sum(g["cost_known"] for g in groups.values())
    return dict(version=VERSION, source="offline_replay" if replay else "events" if start else "historical",
        outcome=outcome(run, error), end_to_end_s=duration,
        trial_total_s=elapsed(start, finish), legacy_duration_s=legacy_duration,
        scoring_s=elapsed(end, finish) if end and end["type"] == "scoring_started" else None,
        first_feedback_s=elapsed(start, first), first_feedback=dict(seq=first["seq"], text=first_message["content"], method="rule-v1", review_required=True) if first else None,
        rounds=rounds if turns_messages else None, models=groups,
        tool_calls=len(tools) if start else sum(len(m.get("tool_calls") or []) for m in messages if m.get("role") == "assistant") if messages else None,
        tool_retries=tool_retries,
        tool_errors=sum(bool(e["payload"].get("error") or (e["payload"].get("result") or {}).get("error")) for e in tool_results) if start else sum(bool(m.get("error")) for m in messages if m.get("role") == "tool") if messages else None,
        tool_duration_s=sum(e["payload"].get("duration_ms", 0) / 1000 for e in tool_results) if start else None,
        reported_cost_usd=sum(costs) if costs else None,
        cost_complete=bool(start and expected and expected == known_count and not replay
                           and all(g["requests"] is not None for g in groups.values() if g["logical_calls"])),
        cost_scope="模型API费用估算（USD）；未计工具、机器费用；缺失用量的请求费用未知",
        retry_scope="HTTP请求层，含SDK重试和结构化回复重试；工具重试仅统计同参数失败后的连续重试")


def distribution(values):
    values = sorted(v for v in values if number(v))
    def percentile(p):
        if not values:
            return None
        index = (len(values) - 1) * p
        low = math.floor(index)
        high = math.ceil(index)
        return values[low] + (values[high] - values[low]) * (index - low)
    return dict(n=len(values), mean=sum(values) / len(values) if values else None,
                p50=percentile(.5), p95=percentile(.95), total=sum(values) if values else None)


def aggregate(metrics):
    terminal = [m for m in metrics if m["outcome"] != "running"]
    successful = sum(m["outcome"] == "success" for m in terminal)
    costs = [m["reported_cost_usd"] for m in terminal if number(m.get("reported_cost_usd"))]
    complete = bool(terminal) and all(m["cost_complete"] for m in terminal)
    return dict(version=VERSION, count=len(metrics), completed=len(terminal), success_count=successful,
        end_to_end=distribution(m["end_to_end_s"] for m in terminal),
        first_feedback=distribution(m["first_feedback_s"] for m in terminal),
        durations_by_outcome={key:distribution(m["end_to_end_s"] for m in terminal if m["outcome"] == key) for key in ("success", "failure", "timeout", "error", "unscored")},
        rounds=distribution(m["rounds"] for m in terminal), tool_calls=distribution(m["tool_calls"] for m in terminal),
        model_calls=distribution(sum(g["logical_calls"] for g in m["models"].values()) if all(g["logical_calls"] is not None for g in m["models"].values()) else None for m in terminal),
        roles={role:{field:sum(vals) if (vals := [m["models"][role][field] for m in metrics if number(m["models"][role].get(field))]) else None
                     for field in ("logical_calls", "requests", "retries", "input_tokens", "output_tokens", "total_tokens", "cached_tokens", "usage_known", "usage_expected", "cost_usd")} for role in ("agent", "user", "judge")},
        reported_cost_usd=sum(costs) if costs else None, cost_complete=complete,
        cost_per_success_usd=sum(costs) / successful if complete and successful else None,
        cost_covered_trials=sum(m["cost_complete"] for m in terminal),
        event_covered_trials=sum(m["source"] == "events" for m in terminal),
        tools_total=sum(m["tool_calls"] or 0 for m in metrics),
        tools_errors=sum(m["tool_errors"] or 0 for m in metrics))
