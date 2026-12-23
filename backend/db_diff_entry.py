"""Run offline DB diagnostics against this experiment's frozen environment."""
import os,pathlib,sys,socket,json,contextlib
run=pathlib.Path(sys.argv[1]).resolve()
root=pathlib.Path(__file__).resolve().parents[1]
if not run.is_relative_to((root/'runs').resolve()):raise ValueError('无效实验目录')
from worker_entry import select_runtime
select_runtime(run)
os.environ['LITELLM_LOCAL_MODEL_COST_MAP']='True'
def no_network(*args,**kwargs):raise RuntimeError('Offline versioned replay')
socket.socket.connect=no_network
try:
    with contextlib.redirect_stdout(sys.stderr):
        from db_diff import cached_diagnosis
        from customer_tools import configured,apply_corrections
        apply_corrections(configured(run),json.loads((run/"config.json").read_text(encoding="utf8"))["domain"])
        value=cached_diagnosis(run,sys.argv[2],bool(int(sys.argv[3])))
    print(json.dumps(value,ensure_ascii=False),flush=True)
except BaseException:
    __import__('traceback').print_exc();os._exit(1)
os._exit(0)
