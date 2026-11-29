"""One fresh judge run on the committed code: stages ingest..judge with an empty LLM cache of its own, so every LLM
answer is new. Writes per-candidate decisions to <out>.json. Never writes the page data or the shared cache."""
import json, sys, time
from pathlib import Path


def main():
    repo, label, cache = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    import domains.llm as llm_mod
    llm_mod.CACHE_DIR = cache  # Llm() puts its cache in CACHE_DIR / "llm": an empty, private one
    from domains.core import ROOT
    from domains.pipelines import Context, cluster, couple, detect, ingest, judge, parse
    ctx = Context(name=repo, repo=ROOT / "work" / repo, log=lambda s: None)
    t = time.time()
    for st in (ingest, parse, couple, cluster, detect, judge):
        st.run(ctx)
    shown = [i["id"] for i in ctx.issues]
    out = {"repo": repo, "label": label, "sha": ctx.sha, "seconds": round(time.time() - t), "llm": ctx.llm_stats,
           "shown": shown,
           "candidates": [{"id": c["id"], "kind": c["kind"], "modules": c["modules"], "files": c["files"],
                           "impact": c["impact"]["score"], "first_verdict": (c.get("review") or {}).get("first_verdict"),
                           "decision": (c.get("review") or {}).get("decision"), "verdict": c.get("verdict"),
                           "discarded": bool(c.get("discarded")), "title": c.get("title"),
                           "reason": (c.get("review") or {}).get("reason")} for c in ctx.candidates]}
    Path(sys.argv[4]).write_text(json.dumps(out, indent=1))
    print(repo, label, "shown", shown, "cost", ctx.llm_stats)


if __name__ == "__main__":
    main()
