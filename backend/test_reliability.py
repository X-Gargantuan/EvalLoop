from reliability import summarize


def test_multitrial():
    ids = ["a", "b", "c", "[x:y]", "empty"]
    scores = [[1, 1, 1], [1, 0, 1], [0, 0, 0], [0, 1]]
    runs = [
        dict(task_id=ids[j], key=f"task-{j}__{i}", reward_info={"reward": v})
        for j, vs in enumerate(scores)
        for i, v in enumerate(vs)
    ]
    out = summarize(ids, 3, runs, [dict(task_id=ids[3], key="task-3__2")])
    assert (out["complete"], out["any_pass"], out["all_pass"]) == (3, 2, 1)
    assert out["counts"] == dict(stable=1, mixed=1, failed=1, incomplete=2, bad=3)
    assert out["bins"] == [1, 0, 1, 1] and out["scored"] == 11 and out["passed"] == 6
    assert out["tasks"][3]["slots"][2]["state"] == "error"


def test_single_and_empty():
    assert summarize(["a"], 5, [], [])["complete"] == 0
    s = summarize(["a"], 1, [dict(key="a__0", reward_info={"reward": 1})], [])
    assert s["any_pass"] == s["all_pass"] == s["complete"] == 1
