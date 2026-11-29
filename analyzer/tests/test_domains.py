"""Pipeline test on a tiny synthetic git repo: `billing` files are coupled only to `orders`, so the detector must flag
them; clustering and the whole result must be identical across runs."""

import subprocess
from pathlib import Path

from domains import plugins
from domains.pipelines import Context, cluster, couple, detect, ingest, parse


def _repo(tmp: Path) -> Path:
    files = {}
    for i in range(8):
        files[f"src/orders/Order{i}.java"] = (
            f"package shop.orders;\nimport shop.orders.Order{(i + 1) % 8};\npublic class Order{i} {{ Order{(i + 1) % 8} next; }}\n")
    for i in range(8):
        files[f"src/catalog/Product{i}.java"] = (
            f"package shop.catalog;\nimport shop.catalog.Product{(i + 1) % 8};\npublic class Product{i} {{ Product{(i + 1) % 8} p; }}\n")
    # billing lives in its own folder but only talks to orders internals
    for i in range(2):
        files[f"src/billing/Invoice{i}.java"] = (
            "package shop.billing;\n" + "".join(f"import shop.orders.Order{k};\n" for k in range(8)) + f"public class Invoice{i} {{}}\n")
    subprocess.run(["git", "init", "-q", str(tmp)], check=True)
    for p, t in files.items():
        (tmp / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp / p).write_text(t)
    env = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "-C", str(tmp), "add", "."], check=True)
    subprocess.run(["git", "-C", str(tmp), *env, "commit", "-qm", "init"], check=True)
    return tmp


def _run(repo: Path) -> Context:
    ctx = Context(name="t", repo=repo, offline=True, log=lambda *_: None)
    for stage in (ingest, parse, couple, cluster, detect):
        stage.run(ctx)
    return ctx


def test_plugins_load():
    langs, fws = plugins.load()
    assert {"java", "php", "typescript", "python"} <= {p.name for p in langs}
    assert {"spring", "symfony"} <= {p.name for p in fws}


def test_detects_misplaced_billing(tmp_path):
    ctx = _run(_repo(tmp_path))
    assert len(ctx.edges) >= 16 + 16
    mis = [c for c in ctx.candidates if c["kind"] == "misplaced"]
    assert mis and mis[0]["modules"] == ["billing", "orders"]
    assert set(mis[0]["files"]) == {"src/billing/Invoice0.java", "src/billing/Invoice1.java"}


def test_repeatable(tmp_path):
    repo = _repo(tmp_path)
    a, b = _run(repo), _run(repo)
    assert a.clustering.clusters == b.clustering.clusters
    assert [c["title"] for c in a.candidates] == [c["title"] for c in b.candidates]


# ---------------------------------------------------------------------------------------------- reviewer

from types import SimpleNamespace

from domains.llm import Llm
from domains.pipelines import judge
from domains.pipelines.review_tools import SPECS, Tools


def _tools(tmp_path) -> Tools:
    ctx = Context(name="t", repo=_repo(tmp_path), offline=True, log=lambda *_: None)
    ingest.run(ctx)
    return Tools(ctx.repo, ctx.sha, ctx.tree)


def test_tools_read_only_at_commit(tmp_path):
    t = _tools(tmp_path)
    assert t.read_file("src/billing/Invoice0.java", 2, 2) .startswith("2: import shop.orders.Order0;")
    (tmp_path / "src/billing/Invoice0.java").write_text("changed")  # the working tree is never read
    assert "import shop.orders.Order0" in t.read_file("src/billing/Invoice0.java")
    assert t.read_file("../../etc/passwd").startswith("error")
    assert "src/billing/Invoice1.java:2:" in t.grep(r"import shop\.orders\.Order0;", "src/billing/")
    assert t.grep("nothing-like-this") == "no matches"
    assert t.list_dir("src") == "billing/\ncatalog/\norders/"


def test_review_evidence_must_match_code(tmp_path):
    t = _tools(tmp_path)
    ev = [{"file": "src/billing/Invoice0.java", "line": 2, "quote": "import shop.orders.Order0;", "shows": "x"},
          {"file": "src/billing/Invoice0.java", "line": 3, "quote": "import shop.payments.Fake;", "shows": "made up"}]
    r = _review("confirm", "likely_violation", ev)
    issue = {"id": "a", "verdict": "unclear", "directions": []}
    judge.apply_review(issue, r, t)
    assert issue["review"]["decision"] == "confirm" and len(issue["review"]["evidence"]) == 1
    assert issue["verdict"] == "likely_violation" and issue["detail"]["start_with"] == "src/billing/Invoice0.java"
    # nothing verified -> the decision does not count and the first-pass verdict stays
    issue = {"id": "b", "verdict": "unclear", "directions": []}
    judge.apply_review(issue, _review("discard", "intended", ev[1:]), t)
    assert issue["review"]["decision"] == "unverified" and not issue.get("discarded") and issue["verdict"] == "unclear"


def test_select_backfills_after_discards():
    pool = [{"id": str(k)} for k in range(10)]
    seen = []

    def review(i):
        seen.append(i["id"])
        i["discarded"] = int(i["id"]) % 2 == 0  # every second one is discarded

    kept = judge.select(pool, review, want=3)
    assert [i["id"] for i in kept] == ["1", "3", "5"] and len(seen) == 6


def test_agent_loop_runs_tools_then_submits(tmp_path, monkeypatch):
    monkeypatch.setattr("domains.llm.CACHE_DIR", tmp_path)
    llm = Llm(offline=True)
    llm.cache = tmp_path
    script = [
        [SimpleNamespace(type="tool_use", id="1", name="grep", input={"pattern": "x"})],
        [SimpleNamespace(type="tool_use", id="2", name="submit", input={"bad": 1})],
        [SimpleNamespace(type="tool_use", id="3", name="submit", input=_review("discard", "intended", []).model_dump())],
    ]
    sent = []

    def create(**kw):
        sent.append({**kw, "messages": list(kw["messages"])})
        return SimpleNamespace(content=script[len(sent) - 1], usage=SimpleNamespace(input_tokens=10, output_tokens=10))

    llm.client = SimpleNamespace(messages=SimpleNamespace(create=create))
    calls = []
    out = llm.agent("sys", "user", SPECS, lambda n, a: calls.append(n) or "no matches", judge.Review, max_turns=3)
    assert out.decision == "discard" and calls == ["grep"] and len(sent) == 3
    assert sent[2]["tool_choice"] == {"type": "tool", "name": "submit"}  # last turn forces the answer
    assert sent[2]["messages"][-1]["content"][0]["is_error"]  # the invalid answer was sent back
    llm.client = None  # cached now: no client needed
    assert llm.agent("sys", "user", SPECS, None, judge.Review, max_turns=3).decision == "discard"


def _review(decision, verdict, evidence) -> judge.Review:
    return judge.Review(evidence=evidence, reason="r", decision=decision, verdict=verdict, title="t", explanation="e", suggested_fix="f",
                        analysis=judge.DetailAnswer(summary="s", expected_direction="d", targets=[], start_with="Invoice0.java",
                                                    steps=["a"], done_when="w", worth_it="w", caveats=""))


# ---------------------------------------------------------------------------------------------- code tour

from domains.pipelines import annotate


def _tour_issue() -> dict:
    back = [{"src": "src/billing/Invoice0.java", "line": 2, "dst": "src/orders/Order0.java"},
            {"src": "src/billing/Invoice0.java", "line": 3, "dst": "src/orders/Order1.java"},
            {"src": "src/billing/Invoice1.java", "line": 4, "dst": "src/orders/Order2.java"}]
    return {
        "id": "back-1", "kind": "back", "modules": ["billing", "orders"], "verdict": "likely_violation", "title": "t",
        "explanation": "e", "suggested_fix": "f",
        "directions": [
            {"from": "billing", "to": "orders", "role": "back", "imports": 3, "sites": back},
            {"from": "orders", "to": "billing", "role": "main", "imports": 1,
             "sites": [{"src": "src/orders/Order1.java", "line": 2, "dst": "src/orders/Order2.java"}]},
        ],
        "review": {"decision": "confirm", "reason": "r",
                   "evidence": [{"file": "src/orders/Order0.java", "line": 3, "quote": "public class Order0 { Order1 next; }",
                                 "shows": "Order0 is the imported class."}]},
        "detail": {"start_with": "src/orders/Order0.java", "steps": ["Move Order0 to a shared module."], "expected_direction": "d",
                   "targets": [{"target": "Order0", "assessment": "easy_to_move", "reason": "Only a type.", "change": "Move it."},
                               {"target": "Order1", "assessment": "inherent_to_design", "reason": "Shared.", "change": "Keep it."}]},
    }


def _tour(tmp_path):
    ctx = Context(name="t", repo=_repo(tmp_path), offline=True, log=lambda *_: None)
    ingest.run(ctx)
    issue = _tour_issue()
    read = annotate.reader(ctx.repo, ctx.tree, annotate.tour_paths(issue))
    return issue, read, annotate.build(issue, read, lambda p: p.split("/")[1])


def test_tour_candidates(tmp_path):
    issue, read, files = _tour(tmp_path)
    # quoted and start files first, then the importing files; the main direction is not a candidate
    assert [f["path"] for f in files] == ["src/orders/Order0.java", "src/billing/Invoice0.java", "src/billing/Invoice1.java"]
    start, inv, _ = files
    assert start["start"] and start["checked"] and [m["kind"] for m in start["marks"]] == ["evidence", "start"]
    assert [(n["line"], n["by"]) for n in start["notes"]] == [(3, "review"), (3, "plan")]
    assert inv["module"] == "billing" and "start" not in inv
    assert [(m["line"], m["kind"], m["text"], m["target"]) for m in inv["marks"]] == [
        (2, "import", "import shop.orders.Order0;", "Order0"), (3, "import", "import shop.orders.Order1;", "Order1")]


def test_tour_without_model_keeps_what_the_analysis_calls_a_problem(tmp_path):
    issue, read, files = _tour(tmp_path)
    inv = files[1]
    assert annotate.annotate_file(issue, inv, read(inv["path"]), lambda *a: None) is False
    # Order0 needs a change (easy to move); Order1 is inherent to the design: no mark, no comment
    assert [m["target"] for m in inv["marks"]] == ["Order0"]
    assert inv["notes"] == [{"line": 2, "text": "Only a type. Move it.", "by": "plan", "target": "Order0", "assessment": "easy_to_move"}]


def test_tour_shows_only_what_the_model_calls_relevant(tmp_path):
    issue, _, _ = _tour(tmp_path)
    sent = []
    answers = {  # by the file in the prompt
        "Invoice0.java": [annotate.Verdict(id="c1", relevant=True, line=2, comment=" Billing  imports Order0. "),
                          annotate.Verdict(id="c2", relevant=False, line=3, comment="Keep this line."),
                          annotate.Verdict(id="c9", relevant=True, line=42, comment="made up")],
        "Invoice1.java": [annotate.Verdict(id="c1", relevant=False, line=4, comment="")],
        "Order0.java": [annotate.Verdict(id="q1", relevant=False, line=3, comment="")],
    }

    def ask(system, user, schema):
        sent.append(user)
        name = next(k for k in answers if f"CODE (src/billing/{k})" in user or f"CODE (src/orders/{k})" in user)
        return annotate.FileVerdicts(items=answers[name])

    ctx = Context(name="t", repo=Path(tmp_path), offline=True, log=lambda *_: None)
    ingest.run(ctx)
    read = annotate.reader(ctx.repo, ctx.tree, annotate.tour_paths(issue))
    assert annotate.tours([issue], read, lambda p: p.split("/")[1], SimpleNamespace(ask=ask), lambda *_: None) == 3
    files = {f["path"]: f for f in issue["tour"]}
    assert set(files) == {"src/orders/Order0.java", "src/billing/Invoice0.java"}  # Invoice1 has nothing relevant
    inv = files["src/billing/Invoice0.java"]
    assert [m["target"] for m in inv["marks"]] == ["Order0"]
    assert inv["notes"] == [{"line": 2, "text": "Billing imports Order0.", "by": "model", "target": "Order0", "assessment": "easy_to_move"}]
    start = files["src/orders/Order0.java"]  # the quote is not relevant; the plan's start stays
    assert [m["kind"] for m in start["marks"]] == ["start"] and [n["by"] for n in start["notes"]] == ["plan"] and "checked" not in start
    prompt = next(u for u in sent if "CODE (src/billing/Invoice0.java)" in u)
    assert '"id": "c2"' in prompt and "2: import shop.orders.Order0;" in prompt and "Only a type." in prompt


def test_annotate_stage_after_offline_judge(tmp_path):
    ctx = _run(_repo(tmp_path))
    judge.run(ctx)  # offline: no verdicts, no detailed analysis
    annotate.run(ctx)
    # nothing decided what the problem is, so the tours show nothing rather than every import
    assert ctx.issues and all(i["tour"] == [] for i in ctx.issues) and "annotate" in ctx.llm_stats
