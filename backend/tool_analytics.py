"""Tool-level telemetry and evidence-linked recovery candidates; no new grading."""
from collections import Counter

VERSION = "tools-v1"
IDENTITY = {"find_user_id_by_name_zip", "find_user_id_by_email"}
CATALOG = {"get_product_details", "get_item_details"}


def resource(args):
    return {str(v) for k,v in args.items() if k.endswith("_id") and not k.startswith("payment")}


def related(failed, success):
    a,b = failed["arguments"], success["arguments"]
    name,other = failed["name"], success["name"]
    if name in IDENTITY and other in IDENTITY:
        return "同一会话后续身份查询成功；需核对是否找到了目标用户"
    if name in CATALOG and other in CATALOG and resource(a) & resource(b):
        return "相同编号改用商品/型号查询工具后成功"
    if name != other:
        return None
    ids_a,ids_b = resource(a),resource(b)
    if ids_a or ids_b:
        normalized_a = {v.lstrip("#") for v in ids_a}
        normalized_b = {v.lstrip("#") for v in ids_b}
        if not normalized_a & normalized_b:
            return None
    elif a != b:
        return None
    return "同工具、同目标后续调用成功；参数可能已修正"


def failure_category(text):
    t = (text or "").lower()
    if "not found" in t:return "查询无匹配"
    if any(x in t for x in ("insufficient", "balance")):return "余额 / 额度限制"
    if any(x in t for x in ("timeout", "timed out", "connection")):return "执行 / 连接异常"
    if any(x in t for x in ("validation", "required", "argument", "json")):return "参数 / 格式问题"
    return "业务拒绝或其他错误"


def trial_tools(run=None, events=(), key="", terminal=False, actor="assistant"):
    run=run or {}
    task_id=run.get("task_id") or key.rpartition("__")[0]
    trial=run.get("trial",0)
    calls={};order=[]
    user_indices=[]
    def ensure(call):
        if call.get("requestor","assistant") != actor:return None
        ident=call.get("id")
        if not ident:return None
        if ident not in calls:
            calls[ident]=dict(id=key+":"+ident,call_id=ident,key=key,task_id=task_id,trial=trial,
                name=call.get("name","未知工具"),arguments=call.get("arguments") or {},
                status="pending",error=None,category=None,result=None,
                started_at=None,finished_at=None,duration_ms=None,message_index=None,event_seq=None,
                position=len(order)+1,recovery=None)
            order.append(ident)
        return calls[ident]
    for index,msg in enumerate(run.get("messages") or [],1):
        if msg.get("role")=="user":user_indices.append(index)
        if msg.get("role")==actor:
            for call in msg.get("tool_calls") or []:
                item=ensure(call)
                if item:item.update(message_index=index,started_at=msg.get("timestamp"))
        elif msg.get("role")=="tool" and msg.get("requestor","assistant")==actor:
            item=calls.get(msg.get("id",msg.get("tool_call_id")))
            if item:
                failed=bool(msg.get("error"))
                item.update(status="failed" if failed else "success",result=msg.get("content"),
                    error=msg.get("content") if failed else None,finished_at=msg.get("timestamp"),result_message_index=index)
    # Enrich completed trajectories; also supports active/failed trials with only events.
    for event in sorted(events,key=lambda e:e.get("seq",0)):
        if event.get("phase")=="scoring":continue
        kind=event.get("type");payload=event.get("payload") or {}
        if kind not in ("tool_call_started","tool_call_finished"):continue
        item=ensure(payload.get("call") or {})
        if not item:continue
        if kind=="tool_call_started":
            item.update(event_seq=event.get("seq"),started_at=item["started_at"] or event.get("timestamp"),start_event=event.get("seq"))
        else:
            result=payload.get("result") or {}
            failed=bool(payload.get("error") or result.get("error"))
            content=result.get("content",payload.get("error"))
            item.update(status="failed" if failed else "success",duration_ms=payload.get("duration_ms"),
                finished_at=item["finished_at"] or event.get("timestamp"),end_event=event.get("seq"))
            if content is not None:item.update(result=content,error=content if failed else None)
    rows=[calls[i] for i in order]
    for i,item in enumerate(rows):
        if item["status"]=="failed":
            item["category"]=failure_category(item["error"])
            for target in rows[i+1:]:
                if target["status"]!="success":continue
                reason=related(item,target)
                if reason:
                    fields=sorted(set(item["arguments"])|set(target["arguments"]))
                    change={k:dict(before=item["arguments"].get(k),after=target["arguments"].get(k)) for k in fields if item["arguments"].get(k)!=target["arguments"].get(k)}
                    user_between=any((item.get("result_message_index") or item.get("message_index") or 0)<u<(target.get("message_index") or 0) for u in user_indices) if run.get("messages") else None
                    item["recovery"]=dict(call_id=target["call_id"],name=target["name"],position=target["position"],
                        reason=reason,arguments=target["arguments"],changes=change,user_intervened=user_between,
                        method="rule-v1",review_required=True)
                    break
            item["recovery_status"]="recovered_candidate" if item["recovery"] else "unresolved" if terminal else "pending"
        else:item["recovery_status"]=None
    return dict(version=VERSION,key=key,task_id=task_id,trial=trial,terminal=terminal,calls=rows,summary=summarize(rows,terminal))


def summarize(calls, terminal=True):
    names=sorted({r["name"] for r in calls})
    def counts(rows):
        c=Counter(r["status"] for r in rows)
        failures=[r for r in rows if r["status"]=="failed"]
        recovered=sum(bool(r.get("recovery")) for r in failures)
        denominator=sum(bool(r.get("recovery")) or r.get("recovery_status")=="unresolved" for r in failures)
        return dict(total=len(rows),success=c["success"],failed=c["failed"],pending=c["pending"],
            recovered=recovered,unresolved=sum(r.get("recovery_status")=="unresolved" for r in failures),
            recovery_pending=sum(r.get("recovery_status")=="pending" for r in failures),
            recovery_evaluated=denominator,recovery_rate=recovered/denominator if denominator else None,
            failure_rate=c["failed"]/(c["success"]+c["failed"]) if c["success"]+c["failed"] else None)
    return dict(**counts(calls),distinct_tools=len(names),
        tools=[dict(name=name,**counts([r for r in calls if r["name"]==name])) for name in names],
        errors=[dict(name=name,count=count) for name,count in Counter(r["category"] for r in calls if r["status"]=="failed").most_common()],
        failed_trials=len({r["key"] for r in calls if r["status"]=="failed"}))


def analyze(runs, errors, events, experiment_terminal=False,actor="assistant"):
    grouped={}
    for e in events:
        if e.get("trial") not in (None,"setup"):grouped.setdefault(e["trial"],[]).append(e)
    run_map={r["key"]:r for r in runs}
    error_keys={r["key"] for r in errors}
    keys=list(dict.fromkeys([*run_map,*error_keys,*grouped]))
    keys.sort(key=lambda key:(grouped.get(key,[{}])[0].get("timestamp",float("inf")),key))
    trials=[trial_tools(run_map.get(key),actor=actor,events=grouped.get(key,[]),key=key,
        terminal=experiment_terminal or key in run_map or key in error_keys) for key in keys]
    calls=[c for t in trials for c in t["calls"]]
    return dict(version=VERSION,summary=summarize(calls),trials=trials,calls=calls)
