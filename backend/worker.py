"""Isolated upstream execution with observation around original calls."""
import concurrent.futures,contextvars,json,sys,threading,time,traceback,uuid
from common import ROOT,STORE,tasks_for,dump,read,digest
from efficiency import trial_metrics,priced_usage
run_dir=STORE/sys.argv[1]
config=read(run_dir/"config.json")
trial_context=contextvars.ContextVar("trial",default="setup")
phase=contextvars.ContextVar("phase",default="interaction")
lock=threading.Lock()
sequence=0
trial_events={}
model_context=contextvars.ContextVar("model_request",default=None)
last_failed_tool={}
def serial(value):
    if hasattr(value,"model_dump"):return value.model_dump(mode="json")
    if isinstance(value,list):return [serial(v) for v in value]
    if isinstance(value,dict):return {k:serial(v) for k,v in value.items()}
    return value
def emit(kind,**payload):
    global sequence
    with lock:
        sequence+=1
        event=dict(seq=sequence,trial=trial_context.get(),phase=phase.get(),type=kind,timestamp=time.time(),monotonic=time.perf_counter(),payload=serial(payload))
        trial_events.setdefault(trial_context.get(),[]).append(event)
        with (run_dir/"events.jsonl").open("a",encoding="utf-8") as f:
            f.write(json.dumps(event,ensure_ascii=False,default=str)+"\n")
def install_observers():
    # Observe HTTP sends rather than changing retry policy. SDK retries and rejected
    # structured-output attempts remain part of the original execution behavior.
    import httpx
    def request_start():
        context=model_context.get()
        if context is None:return None
        context["attempt"]+=1
        request_id=uuid.uuid4().hex
        emit("model_request_started",call_id=context["id"],request_id=request_id,
             attempt=context["attempt"],retry=context["attempt"]>1,model=context["model"])
        return context,request_id,time.perf_counter()
    def request_end(info,response=None,error=None):
        if info is None:return
        context,request_id,start=info
        usage=cost=None
        if response is not None and response.is_stream_consumed:
            try:
                data=response.json()
                usage=data.get("usage")
                if usage:
                    price=config.get("model_pricing",{}).get(context["model"])
                    if price:
                        cost=priced_usage(usage,price)
                    else:
                        from litellm import completion_cost
                        try:cost=completion_cost(completion_response=data)
                        except Exception:
                            try:cost=completion_cost(completion_response=data,model=context["model"])
                            except Exception:pass
            except (ValueError,AttributeError):pass
        emit("model_request_failed" if error else "model_request_finished",
             call_id=context["id"],request_id=request_id,attempt=context["attempt"],
             duration_ms=(time.perf_counter()-start)*1000,status=response.status_code if response is not None else None,
             usage=usage,cost=cost,error=type(error).__name__ if error else None)
    send=httpx.Client.send
    def observed_send(self,*args,**kwargs):
        info=request_start()
        try:response=send(self,*args,**kwargs)
        except Exception as exc:
            request_end(info,error=exc);raise
        request_end(info,response=response)
        return response
    httpx.Client.send=observed_send
    async_send=httpx.AsyncClient.send
    async def observed_async_send(self,*args,**kwargs):
        info=request_start()
        try:response=await async_send(self,*args,**kwargs)
        except Exception as exc:
            request_end(info,error=exc);raise
        request_end(info,response=response)
        return response
    httpx.AsyncClient.send=observed_async_send
    import tau2.runner.simulation as sim
    evaluate=sim.evaluate_simulation
    def score(*args,**kwargs):
        token=phase.set("scoring")
        emit("scoring_started")
        try:
            result=evaluate(*args,**kwargs)
            emit("scoring_finished",reward=serial(result))
            return result
        finally:
            phase.reset(token)
    sim.evaluate_simulation=score
    import tau2.utils.llm_utils as llm
    original=llm.generate
    target=original
    import os
    replay=os.environ.get("TAU_PLATFORM_REPLAY_SOURCE")
    if replay:
        import socket
        def no_network(*args,**kwargs):
            raise RuntimeError("Network disabled during offline replay")
        socket.socket.connect=no_network
        # Offline verification only. Replay saved model messages through real tools and evaluator.
        from tau2.data_model.message import AssistantMessage,UserMessage
        sample=read(__import__("pathlib").Path(replay))["simulations"][0]
        queues={role:iter([m for i,m in enumerate(sample["messages"]) if m["role"]==role and i>0]) for role in ("assistant","user")}
        def original(*args,**kwargs):
            role="assistant" if kwargs.get("call_name")=="agent_response" else "user"
            time.sleep(float(os.environ.get("TAU_PLATFORM_REPLAY_DELAY","0")))
            data=dict(next(queues[role]))
            data["role"]="assistant"
            for field in ("turn_idx","timestamp","is_final_chunk","is_final","recipient"):
                data.pop(field,None)
            return AssistantMessage.model_validate(data)
    def observed(*args,**kwargs):
        ident=uuid.uuid4().hex
        start=time.perf_counter()
        context_token=model_context.set(dict(id=ident,attempt=0,model=kwargs.get("model")))
        messages=kwargs.get("messages",args[1] if len(args)>1 else [])
        judge_settings=read(run_dir/'versions/standard/settings.json',{})
        if phase.get()=='scoring' and judge_settings.get('extra_judge_instructions'):
            from tau2.data_model.message import SystemMessage
            messages=[*messages,SystemMessage(role='system',content=judge_settings['extra_judge_instructions'])]
            if 'messages' in kwargs:kwargs={**kwargs,'messages':messages}
            else:args=tuple(messages if i==1 else v for i,v in enumerate(args))
        emit("model_call_started",call_id=ident,model=kwargs.get("model"),
             role=kwargs.get("call_name"),messages=serial(messages),replay=bool(replay),
             tools=[t.openai_schema for t in kwargs.get("tools") or []])
        try:
            result=original(*args,**kwargs)
            reply=serial(result)
            if kwargs.get("call_name")=="user_simulator_response":
                reply={**reply,"role":"user"}
            emit("model_call_finished",call_id=ident,duration_ms=(time.perf_counter()-start)*1000,message=reply)
            return result
        except Exception as exc:
            emit("model_call_failed",call_id=ident,error=str(exc),duration_ms=(time.perf_counter()-start)*1000)
            raise
        finally:model_context.reset(context_token)
    for name,module in list(sys.modules.items()):
        if name.startswith("tau2.") and module and getattr(module,"generate",None) is target:
            setattr(module,"generate",observed)
    llm.generate=observed
    from tau2.environment.environment import Environment
    original_tool=Environment.get_response
    def tool(self,message):
        start=time.perf_counter()
        call=serial(message)
        fingerprint=digest({k:call.get(k) for k in ("name","arguments","requestor")})
        key=trial_context.get()
        emit("tool_call_started",call=call,retry=last_failed_tool.get(key)==fingerprint)
        try:
            result=original_tool(self,message)
            last_failed_tool[key]=fingerprint if getattr(result,"error",None) else None
            emit("tool_call_finished",call=call,result=serial(result),duration_ms=(time.perf_counter()-start)*1000)
            return result
        except Exception as exc:
            last_failed_tool[key]=fingerprint
            emit("tool_call_finished",call=call,error=type(exc).__name__,duration_ms=(time.perf_counter()-start)*1000)
            raise
    Environment.get_response=tool
def main():
    import tau2.config as defaults
    import tau2.evaluator.evaluator_nl_assertions as nl
    from tau2.data_model.semantic_communication import CommunicateScoring
    from tau2.data_model.simulation import TextRunConfig
    from tau2.runner.batch import run_single_task
    defaults.DEFAULT_LLM_NL_ASSERTIONS=config["assertion_model"]
    defaults.DEFAULT_LLM_NL_ASSERTIONS_ARGS={}
    nl.DEFAULT_LLM_NL_ASSERTIONS=config["assertion_model"]
    nl.DEFAULT_LLM_NL_ASSERTIONS_ARGS={}
    from agent_versions import register_snapshot
    from tau2.data_model.tasks import Task
    from component_versions import verify_snapshots
    verify_snapshots(run_dir)
    agent_name=register_snapshot(run_dir) if (run_dir/"agent_version").exists() else config["agent"]
    from tau2.registry import registry
    # Policy belongs to the selected customer-service release, not the DB release.
    policy_file=run_dir/'agent_version/policies'/config['language']/(config['domain']+'.md')
    if not policy_file.exists():policy_file=run_dir/'agent_version/policies'/(config['domain']+'.md')
    if not policy_file.exists() and read(run_dir/'agent_version/version.json',{}).get('layout_version')==2:
        raise ValueError('客服版本缺少当前业务域和语言的政策副本')
    if policy_file.exists():
        constructor=registry.get_env_constructor(config['domain'])
        def with_policy(**kwargs):
            kwargs['policy']=policy_file.read_text(encoding='utf-8')
            return constructor(**kwargs)
        registry._domains[config['domain']]=with_policy
    user_settings=read(run_dir/'versions/user/settings.json',{})
    if user_settings.get('extra_guidelines'):
        from tau2.user.user_simulator import UserSimulator
        original_guidelines=UserSimulator.global_simulation_guidelines.fget
        UserSimulator.global_simulation_guidelines=property(lambda self:original_guidelines(self)+'\n\n'+user_settings['extra_guidelines'])
    standard=read(run_dir/'versions/standard/settings.json',{})
    from tau2.evaluator.evaluator import EvaluationType
    evaluation_type=EvaluationType(standard.get('evaluation_type','all'))
    from customer_tools import configured,apply_corrections
    apply_corrections(configured(run_dir),config["domain"])
    install_observers()
    saved=read(run_dir/"tasks.json")
    expected=read(run_dir/"source.json",{}).get("tasks_sha256")
    if expected and digest(saved)!=expected:raise ValueError("题目快照校验失败")
    selected={row["id"]:(Task.model_validate(row["task"]),row["canonical_id"]) for row in saved}
    pairs=[selected[i] for i in config["task_ids"]]
    scorer=CommunicateScoring.model_validate(dict(scorer="semantic",judge=dict(model=config["judge_model"],model_args={})))
    template=TextRunConfig(domain=config["domain"],language=config["language"],agent=agent_name,
        llm_agent=config["agent_model"],llm_user=config["user_model"],llm_args_agent={},llm_args_user={},
        max_steps=config["max_steps"],communicate_scoring=scorer)
    from tau2.data_model.language import LanguageTaskInfo
    original_context=read(run_dir/"retest_context.json")
    sources=read(run_dir/'retest_sources.json',{})
    def execute(task,cid,index):
        import re
        slug=task.id if re.fullmatch(r"[A-Za-z0-9_-]{1,70}",task.id) else "task-"+digest(task.id)[:24]
        key=f"{slug}__{index}"
        if config.get("_iteration_resume") and (run_dir/(key+".result.json")).is_file():
            return
        trial_context.set(key)
        if (run_dir/"stop").exists():return
        emit("trial_started",task_id=task.id,canonical_id=cid,trial=index)
        start=time.perf_counter()
        value={};error=None
        try:
            source=sources.get(task.id,{})
            seed=source.get('seed',config.get('seed',300))+index
            recorded=source.get('language_context',original_context)
            language_context=LanguageTaskInfo.model_validate(recorded) if recorded else None
            if language_context:
                from tau2.multilingual.runtime import task_context
                try:task_context(template,task,context=language_context)
                except ValueError:
                    emit('retest_context_changed',reason='所选环境或题目版本已变化，按原种子重新解析上下文')
                    language_context=None
            value=serial(run_single_task(template,task,seed=seed,
                                       language_context=language_context,evaluation_type=evaluation_type))
            value["trial"]=index
            dump(run_dir/(key+".result.json"),value)
            emit("trial_finished",result=value.get("reward_info"),duration_ms=(time.perf_counter()-start)*1000)
        except Exception as exc:
            error=dict(task_id=task.id,error=str(exc),trace=traceback.format_exc())
            dump(run_dir/(key+".error.json"),dict(task_id=task.id,error=str(exc),trace=traceback.format_exc()))
            emit("trial_failed",error=str(exc))
        finally:
            dump(run_dir/(key+".efficiency.json"),trial_metrics(value,trial_events.get(key,[]),error))
            trial_events.pop(key,None)
            last_failed_tool.pop(key,None)
    emit("experiment_started")
    with concurrent.futures.ThreadPoolExecutor(config["concurrency"]) as pool:
        pending=set()
        units=iter((t,cid,i) for t,cid in pairs for i in range(config["trials"]))
        while True:
            while len(pending)<config["concurrency"] and not (run_dir/"stop").exists():
                unit=next(units,None)
                if unit is None:break
                pending.add(pool.submit(execute,*unit))
            if not pending:break
            done,pending=concurrent.futures.wait(pending,return_when=concurrent.futures.FIRST_COMPLETED)
            for f in done:f.result()
    emit("experiment_finished")
if __name__=="__main__":main()



