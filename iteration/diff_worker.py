"""Offline, isolated replay using the imported runtime, never the live experiment."""

from ledger import *
import socket, sys

j = fetch(sys.argv[1])
base = src(j) / "base"
sys.path.insert(0, str(ROOT / "backend"))
from worker_entry import select_runtime

select_runtime(base)
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"


def deny(*a, **kw):
    raise RuntimeError("offline")


socket.socket.connect = deny
from db_diff import diagnose
from loguru import logger

logger.remove()
cfg = read(base / "config.json")
from customer_tools import configured, apply_corrections

corrections = configured(base)
if len(sys.argv) > 2:
    delta = read(root(j) / safe(sys.argv[2]) / "delta.json")
    corrections = delta.get("tools") or corrections
apply_corrections(corrections, cfg["domain"])
tasks = {t["id"]: t["task"] for t in read(base / "tasks.json")}
if len(sys.argv) > 2:
    tasks.update(delta.get("tasks", {}))
directory = root(j) if len(sys.argv) == 2 else (root(j) / safe(sys.argv[2]))
files = case_results(j) if directory == root(j) else directory.glob("*.result.json")
for f in files:
    r = read(f)
    if ((r.get("reward_info") or {}).get("db_check") or {}).get(
        "db_match"
    ) is not False:
        continue
    dest = directory / "diff" / f.name
    if not dest.exists():
        write(dest, diagnose(cfg, tasks[r["task_id"]], r))
