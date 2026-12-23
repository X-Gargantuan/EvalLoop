"""Only the validation process gets the selected tasks."""

from storage import *
import runpy

directory = Path(sys.argv[1]).resolve()
runtime = PACK / safe(read(directory / "origin.json")) / "base/runtime"
assert directory.is_relative_to(JOBS.resolve())
if (directory / "runtime.json").exists():
    files = {
        p.relative_to(runtime).as_posix(): digest(p)
        for p in runtime.rglob("*")
        if p.is_file()
        and "__pycache__" not in p.parts
        and p != runtime / "version.json"
    }
    req(
        hashlib.sha256(
            json.dumps(files, sort_keys=True, default=str).encode()
        ).hexdigest()
        == read(directory / "runtime.json")["fingerprint"],
        "运行快照已变化",
    )
os.environ.update(
    TAU_PLATFORM_RUNTIME_SOURCE=str(runtime),
    TAU2_DATA_DIR=str(runtime / "data"),
    LITELLM_LOCAL_MODEL_COST_MAP="True",
)
sys.path.insert(0, str(ROOT / "backend"))
import common

common.STORE = directory.parent
from tau2.registry import registry
from tau2.data_model.tasks import Task
from agent_versions import register_snapshot
from component_versions import verify_snapshots

verify_snapshots(directory)
for row in read(directory / "tasks.json"):
    Task.model_validate(row["task"])
if (directory / "delta.json").exists() and read(directory / "delta.json").get("tasks"):
    from tau2.data_model.simulation import TextRunConfig
    from tau2.data_model.language import LanguageTaskInfo
    from tau2.multilingual.runtime import task_context
    from tau2.runner.build import _build_env_kwargs

    cfg = read(directory / "config.json")
    contexts = read(directory / "retest_sources.json")
    for row in read(directory / "tasks.json"):
        if row["id"] not in read(directory / "delta.json")["tasks"]:
            continue
        task = Task.model_validate(row["task"])
        tc = TextRunConfig(
            domain=cfg["domain"],
            language=cfg["language"],
            agent=cfg.get("agent", "llm_agent"),
            seed=cfg["seed"],
        )
        raw = contexts[row["id"]]["language_context"]
        original = next(
            x["task"]
            for x in read(runtime.parent / "tasks.json")
            if x["id"] == row["id"]
        )
        # Verify the frozen input first, then resolve the edited task under the
        # same language binding. Never copy a different payload's digest.
        if raw:
            prepared = LanguageTaskInfo.model_validate(raw)
            from tau2.multilingual.runtime import task_digest

            prior_task = (
                task
                if prepared.task_sha256 == task_digest(task)
                else Task.model_validate(original)
            )
            task_context(tc, prior_task, context=prepared)
        req(
            task.id == row["id"]
            and row["task"] == read(directory / "delta.json")["tasks"][row["id"]],
            "候选题目与修订记录不一致",
        )
        ctx = task_context(tc, task, context=None)
        contexts[row["id"]]["language_context"] = ctx.model_dump(mode="json")
        env = registry.get_env_constructor(cfg["domain"])(
            **_build_env_kwargs(tc, task, language_context=ctx)
        )
        st = task.initial_state
        env.set_state(
            initialization_data=st.initialization_data if st else None,
            initialization_actions=st.initialization_actions if st else None,
            message_history=(st.message_history or []) if st else [],
            strict=True,
        )
        prior = {
            a.action_id: a
            for a in Task.model_validate(original).evaluation_criteria.actions or []
        }
        pending = set()
        for action in task.evaluation_criteria.actions or []:
            name = action.name
            lookup = "identity" if name.startswith("find_user_id_by_") else name
            try:
                env.make_tool_call(
                    tool_name=name, requestor=action.requestor, **action.arguments
                )
                pending.discard(lookup)
            except ValueError:
                if (
                    not name.startswith(("find_user_id_by_", "get_"))
                    or prior.get(action.action_id) != action
                ):
                    raise
                pending.add(lookup)
        req(not pending, "参考查询失败且没有后续成功查询")
    if "--check" not in sys.argv:
        write(directory / "retest_sources.json", contexts)
if "--check" in sys.argv:
    if (directory / "agent_version").exists():
        register_snapshot(directory)
    print("preflight OK")
    sys.exit()
original = registry.get_agent_factory
delta = read(directory / "delta.json")


if isinstance(delta, dict):
    import agent_versions
    from tau2.user.user_simulator import UserSimulator

    if delta.get("tools"):
        from customer_tools import apply_corrections

        apply_corrections(delta["tools"], read(directory / "config.json")["domain"])
    user_delta = delta.get("模拟用户", "")
    if user_delta:
        original_user = UserSimulator.global_simulation_guidelines.fget
        UserSimulator.global_simulation_guidelines = property(
            lambda self: original_user(self)
            + (
                "\n"
                if read(directory / "versions/user/settings.json").get(
                    "extra_guidelines"
                )
                else "\n\n"
            )
            + user_delta
        )
    customer_delta = delta.get("客服", "")
    if customer_delta:
        # Keep the verified original module and append the same system message as a published release.
        def register(path):
            name = register_snapshot(path)
            base = original(name)

            def build(*a, **kw):
                agent = base(*a, **kw)
                init = agent.get_init_state

                def state(message_history=None):
                    from tau2.data_model.message import SystemMessage

                    value = init(message_history)
                    old = (
                        read(directory / "agent_version/version.json")
                        .get("instructions", "")
                        .strip()
                    )
                    if old:
                        value.system_messages.pop()
                    value.system_messages.append(
                        SystemMessage(
                            role="system", content=(old + "\n" + customer_delta).strip()
                        )
                    )
                    return value

                agent.get_init_state = state
                return agent

            registry.register_agent_factory(build, name + "_iteration")
            return name + "_iteration"

        agent_versions.register_snapshot = register
else:

    def factory(name):
        f = original(name)

        def build(tools, domain_policy, **kwargs):
            return f(
                tools=tools,
                domain_policy=domain_policy + ("\n" + delta if delta else ""),
                **kwargs
            )

        return build

    registry.get_agent_factory = factory
sys.argv = [sys.argv[0], directory.name]
runpy.run_path(str(ROOT / "backend/worker.py"), run_name="__main__")
