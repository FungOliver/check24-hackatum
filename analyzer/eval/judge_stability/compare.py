"""Compare the fresh judge runs (A, B, from fresh_run.py) with the committed run (C, web/public/domains-data/<repo>.json)
of each repository. Usage: uv run python eval/judge_stability/compare.py <runs dir> <repo>...; writes results.json next
to the runs dir."""
import json, sys
from itertools import combinations
from pathlib import Path

S = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[3]


def load(repo):
    runs = {l: json.loads((RUNS / f"{repo}-{l}.json").read_text()) for l in "AB" if (RUNS / f"{repo}-{l}.json").exists()}
    page = json.loads((ROOT / "web/public/domains-data" / f"{repo}.json").read_text())
    return runs, page


RUNS = S / "runs"


def main():
    global RUNS
    RUNS = Path(sys.argv[1])
    res = {}
    for repo in sys.argv[2:]:
        runs, page = load(repo)
        if len(runs) < 2:
            print(repo, "missing runs"); continue
        A, B = runs["A"], runs["B"]
        same_cands = [(c["id"], c["kind"], sorted(c["files"]), c["impact"]) for c in A["candidates"]] == \
                     [(c["id"], c["kind"], sorted(c["files"]), c["impact"]) for c in B["candidates"]]
        ids = [c["id"] for c in A["candidates"]]
        page_ids = {i["id"] for i in page["issues"]} | {d["id"] for d in page["discarded"]}
        committed_match = page["stats"]["candidates"] == len(ids) and page_ids <= set(ids) and page["sha"] == A["sha"]
        kept = {
            "A": {c["id"] for c in A["candidates"] if not c["discarded"]},
            "B": {c["id"] for c in B["candidates"] if not c["discarded"]},
            "C": set(ids) - {d["id"] for d in page["discarded"]},
        }
        shown = {"A": A["shown"], "B": B["shown"], "C": [i["id"] for i in page["issues"]]}
        verdict = {"A": {c["id"]: c["verdict"] for c in A["candidates"]}, "B": {c["id"]: c["verdict"] for c in B["candidates"]},
                   "C": {i["id"]: i["verdict"] for i in page["issues"]}}
        decision = {"A": {c["id"]: c["decision"] for c in A["candidates"]}, "B": {c["id"]: c["decision"] for c in B["candidates"]}}
        pairs = list(combinations("ABC", 2))
        kd = {f"{a}{b}": sum((i in kept[a]) == (i in kept[b]) for i in ids) for a, b in pairs}
        all3 = sum(len({i in kept[l] for l in "ABC"}) == 1 for i in ids)
        top = {f"{a}{b}": len(set(shown[a]) & set(shown[b])) for a, b in pairs}
        same_order = {f"{a}{b}": [x for x in shown[a] if x in shown[b]] == [x for x in shown[b] if x in shown[a]] for a, b in pairs}
        in_all = [i for i in shown["C"] if i in shown["A"] and i in shown["B"]]
        union = sorted(set(shown["A"]) | set(shown["B"]) | set(shown["C"]), key=ids.index)
        vagree = {f"{a}{b}": (sum(verdict[a][i] == verdict[b][i] for i in set(shown[a]) & set(shown[b])), len(set(shown[a]) & set(shown[b]))) for a, b in pairs}
        dis = [i for i in ids if len({i in kept[l] for l in "ABC"}) > 1]
        byid = {c["id"]: c for c in A["candidates"]}
        cost = {l: round(r["llm"].get("cost_usd", 0) + r["llm"].get("review", {}).get("cost_usd", 0), 2) for l, r in runs.items()}
        res[repo] = dict(candidates=len(ids), same_candidates=same_cands, committed_match=committed_match, keep_agree=kd, keep_all3=all3,
                         top5_overlap=top, same_relative_order=same_order, shown_in_all3=in_all, shown_union=union,
                         n_shown={l: len(v) for l, v in shown.items()}, verdict_agree=vagree, cost=cost,
                         confirm={l: sum(v == "confirm" for v in decision[l].values()) for l in "AB"},
                         revise={l: sum(v == "revise" for v in decision[l].values()) for l in "AB"},
                         discard={l: sum(v == "discard" for v in decision[l].values()) for l in "AB"},
                         borderline=[{"id": i, "impact": byid[i]["impact"], "kept_in": "".join(l for l in "ABC" if i in kept[l]),
                                      "titleA": byid[i]["title"], "reasonA": byid[i]["reason"],
                                      "reasonB": next(c["reason"] for c in B["candidates"] if c["id"] == i)} for i in dis],
                         shown_detail=[{"id": i, "impact": byid[i]["impact"], "in": "".join(l for l in "ABC" if i in shown[l]),
                                        "title": next((x["title"] for x in page["issues"] if x["id"] == i), byid[i]["title"])} for i in union])
    print(json.dumps(res, indent=1, ensure_ascii=False))
    (RUNS.parent / "results.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
