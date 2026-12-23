def analyze(runs, tasks):
    by_id = {t["id"]: t["task"]["evaluation_criteria"] or {} for t in tasks}
    checks = []
    for r in runs:
        score = r.get("reward_info") or {}
        basis = score.get("reward_basis") or []
        if "COMMUNICATE" not in basis:
            continue
        actual = list(score.get("communicate_checks") or [])
        for info in by_id.get(r["task_id"], {}).get("communicate_info") or []:
            hit = next((c for c in actual if c["info"] == info), None)
            if hit:
                actual.remove(hit)
            checks.append(
                dict(
                    key=r["key"],
                    task_id=r["task_id"],
                    trial=r.get("trial",0),
                    info=info,
                    met=hit and hit["met"],
                    reason=hit and hit.get("justification"),
                )
            )
    return dict(checks=checks)
