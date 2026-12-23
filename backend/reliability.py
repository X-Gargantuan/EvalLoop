"""Per-task observed reliability at the configured k. No imputation."""

from collections import Counter


def summarize(ids, k, runs, errors):
    rows = {tid: [None] * k for tid in ids}
    for items, failed in ((errors, True), (runs, False)):
        for r in items:
            prefix, _, suffix = r["key"].rpartition("__")
            i = int(suffix) if suffix.isdigit() else r.get("trial", 0)
            tid = r.get("task_id", prefix)
            if tid not in rows or not 0 <= i < k:
                continue
            score = (r.get("reward_info") or {}).get("reward")
            state = (
                "error"
                if failed
                else "pass" if score == 1 else "fail" if score == 0 else "unknown"
            )
            rows[tid][i] = dict(state=state, key=r["key"])
    tasks = []
    counts = Counter()
    bins = [0] * (k + 1)
    for tid, slots in rows.items():
        states = Counter(s["state"] for s in slots if s)
        p, f = states["pass"], states["fail"]
        group = (
            "incomplete"
            if p + f < k
            else "stable" if p == k else "failed" if f == k else "mixed"
        )
        counts[group] += 1
        if f:
            counts["bad"] += 1
        if p + f == k:
            bins[p] += 1
        tasks.append(
            dict(
                id=tid,
                slots=slots,
                group=group,
                passed=p,
                failed=f,
                errors=states["error"],
            )
        )
    complete = sum(bins)
    passed = sum(t["passed"] for t in tasks)
    scored = passed + sum(t["failed"] for t in tasks)
    return dict(
        k=k,
        counts=counts,
        bins=bins,
        complete=complete,
        passed=passed,
        scored=scored,
        any_pass=complete - bins[0],
        all_pass=bins[k],
        tasks=tasks,
    )
