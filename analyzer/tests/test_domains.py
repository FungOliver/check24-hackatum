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
    # impact: the 16 imports connect 2 + 8 files, each changed once (one commit); none is published API
    imp = mis[0]["impact"]
    assert (imp["imports"], imp["files"], imp["changes"], imp["score"]) == (16, 10, 10, 20.0)
    assert imp["reason"] == "16 imports connect 10 files, which changed 10 times in 2 years"
    assert all("_ends" not in d for c in ctx.candidates for d in c["directions"])
    assert [c["impact"]["score"] for c in ctx.candidates] == sorted((c["impact"]["score"] for c in ctx.candidates), reverse=True)


def test_impact_orders_review_and_page():
    def c(id, verdict, score):
        return {"id": id, "verdict": verdict, "impact": {"score": score}}

    pool = [c("a", "likely_violation", 10), c("b", "unclear", 50), c("c", "intended", 99), c("d", "likely_violation", 30)]
    # the reviewer reads every candidate, highest impact first, whatever the first pass (no code seen) said
    assert [i["id"] for i in judge.to_review(pool)] == ["c", "b", "d", "a"]
    # the page: by impact only (a verdict that flips between runs does not reorder); 'intended' and discarded are out
    assert [i["id"] for i in judge.top(pool)] == ["b", "d", "a"]
    pool[1]["discarded"] = True
    assert [i["id"] for i in judge.top(pool)] == ["d", "a"]


def test_same_named_folders_of_one_language_get_unique_modules():
    paths = [f"services/src/main/java/org/keycloak/services/util/S{k}.java" for k in range(5)]
    paths += [f"common/src/main/java/org/keycloak/common/util/C{k}.java" for k in range(5)]
    paths += [f"services/src/main/java/org/keycloak/{m}/F{k}.java" for m in ("protocol", "models") for k in range(8)]
    paths += [f"src/main/java/exam/E{k}.java" for k in range(3)] + [f"src/main/webapp/app/exam/e{k}.ts" for k in range(3)]
    mod = module_keys(paths)
    assert mod["services/src/main/java/org/keycloak/services/util/S0.java"] == "services/util"
    assert mod["common/src/main/java/org/keycloak/common/util/C0.java"] == "common/util"
    # one folder per language: the server and the client side of one feature stay one module
    assert mod["src/main/java/exam/E0.java"] == mod["src/main/webapp/app/exam/e0.ts"] == "exam"
    keyer = ModuleKeyer(mod)
    assert all(keyer.derive(p) == m for p, m in mod.items())
    assert keyer.key("services/src/main/java/org/keycloak/services/util/Old.java") == "services/util"
    assert keyer.key("other/src/main/java/org/keycloak/other/util/X.java") is None  # 'util' alone is ambiguous now


def test_consensus_keeps_what_most_seeds_find():
    def c(kind, files, score, title="t"):
        return {"kind": kind, "files": files, "score": score, "title": title, "impact": {"score": score}}

    stable = [c("back", ["a", "b"], s) for s in (5, 7, 6)]
    runs = [[stable[0], c("misplaced", ["x"], 9)], [stable[1]], [stable[2], c("misplaced", ["x", "y"], 1)]]
    out = detect.consensus(runs, min_agree=0.6)
    assert sorted((i["kind"], i["agree"]) for i in out) == [("back", 1.0), ("misplaced", 0.67)]
    assert next(i for i in out if i["kind"] == "back")["score"] == 6  # the median run by impact provides the data
    assert detect.consensus(runs, min_agree=1.0)[0]["kind"] == "back" and len(detect.consensus(runs, min_agree=1.0)) == 1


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


# ---------------------------------------------------------------------------------------------- co-change

from domains.core import Commit
from domains.pipelines.couple import cochange


def _c(k, files, subject="feat: change", author="dev"):
    return Commit(f"{k:040x}", 1_000_000 - k, author, f"{author}@example.com", subject, files)


def test_cochange_strength_and_filters():
    big = [f"f{i}" for i in range(41)]
    commits = [_c(0, ["a", "b"]), _c(1, ["a", "b"]), _c(2, ["a", "b", "c"]), _c(3, ["a", "c"]),
               _c(4, ["a", "b"], author="dependabot[bot]"), _c(5, big)]
    cc = cochange(commits, {"a", "b", "c", *big})
    # the bot commit and the commit with more than MAX_FILES files are left out
    assert cc.window["human_commits"] == 5 and cc.window["used_commits"] == 4 and cc.window["skipped"] == {"large": 1}
    # a: 4 commits, b: 3, shared 3 -> 3 / min(4, 3); a-c (2) and b-c (1) share fewer than MIN_SHARED commits
    assert cc.shared == {("a", "b"): 3} and cc.pairs[("a", "b")] == 1.0


# ---------------------------------------------------------------------------------------------- drift

import os
import time

from domains.pipelines import drift
from domains.pipelines.cluster import ModuleKeyer, module_keys


def _commit(repo: Path, files: dict[str, str | None], subject: str, date: str) -> None:
    """Write (None = delete) the files and commit them at `date` (ISO)."""
    for p, t in files.items():
        if t is None:
            subprocess.run(["git", "-C", str(repo), "rm", "-q", p], check=True)
        else:
            (repo / p).parent.mkdir(parents=True, exist_ok=True)
            (repo / p).write_text(t)
    env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", subject],
                   check=True, env=env)


def _java(pkg: str, cls: str, imports: list[str]) -> str:
    body = "".join(f"    int f{k}() {{ return {k}; }}\n" for k in range(10))  # enough unchanged lines to detect renames
    return f"package shop.{pkg};\n" + "".join(f"import shop.{i};\n" for i in imports) + f"public class {cls} {{\n{body}}}\n"


def _drift_repo(tmp: Path) -> Path:
    """orders is built on catalog (each Order imports a Product); catalog imports orders back: 1 import in January,
    3 from March, 4 from July. In May the folder catalog is renamed to products, which must not count as drift."""
    subprocess.run(["git", "init", "-q", str(tmp)], check=True)
    files = {}
    for i in range(6):
        files[f"src/orders/Order{i}.java"] = _java("orders", f"Order{i}", [f"orders.Order{(i + 1) % 6}", f"catalog.Product{i}"])
        files[f"src/catalog/Product{i}.java"] = _java("catalog", f"Product{i}", [f"catalog.Product{(i + 1) % 6}"] + (["orders.Order0"] if i == 0 else []))
    _commit(tmp, files, "init", "2025-01-15T12:00:00Z")
    _commit(tmp, {f"src/catalog/Product{i}.java": _java("catalog", f"Product{i}", [f"catalog.Product{(i + 1) % 6}", f"orders.Order{i}"]) for i in (1, 2)},
            "Add pricing hooks (#12)", "2025-03-10T12:00:00Z")
    renamed: dict[str, str | None] = {f"src/catalog/Product{i}.java": None for i in range(6)}
    for i in range(6):
        renamed[f"src/products/Product{i}.java"] = (tmp / f"src/catalog/Product{i}.java").read_text().replace("shop.catalog", "shop.products")
        renamed[f"src/orders/Order{i}.java"] = (tmp / f"src/orders/Order{i}.java").read_text().replace("shop.catalog.", "shop.products.")
    _commit(tmp, renamed, "Rename catalog to products", "2025-05-05T12:00:00Z")
    _commit(tmp, {"src/products/Product3.java": _java("products", "Product3", ["products.Product4", "orders.Order3"])},
            "More hooks (#15)", "2025-07-20T12:00:00Z")
    return tmp


def test_drift_follows_a_growing_back_dependency_through_a_rename(tmp_path):
    ctx = _run(_drift_repo(tmp_path))
    det = detect.Detector(ctx)
    back, main = det.flow("products", "orders"), det.flow("orders", "products")
    assert back["imports"] == 4 and main["imports"] == 6
    ctx.issues = [{"id": "back-1", "kind": "back", "modules": ["products", "orders"], "files": [], "directions": [back, main]}]
    ctx.drift_months = 12
    drift.run(ctx)
    snaps = ctx.drift["snapshots"]
    # month ends Jan, Mar, May (no commit in Feb, Apr, Jun) and HEAD
    assert [time.strftime("%Y-%m-%d", time.gmtime(s["date"])) for s in snaps] == ["2025-01-15", "2025-03-10", "2025-05-05", "2025-07-20"]
    assert all(s["placed"] == 1.0 for s in snaps)  # src/catalog maps to products through the rename
    d = ctx.issues[0]["drift"]
    assert d["series"] == [1, 3, 3, 4] and d["main_series"] == [6, 6, 6, 6]
    assert d["series"][-1] == back["imports"]  # the HEAD value is the issue's count
    assert d["status"] == "growing" and d["then"] == 1 and d["now"] == 4 and d["before_window"]
    # git blame of the 4 import lines: 2 from #12, 1 from #15, 1 from the first commit (a full clone: a real origin)
    assert d["blamed"] == 4
    assert [(c["imports"], c["pr"], c["before_history"]) for c in d["origin"]] == [(2, 12, False), (1, 15, False), (1, None, False)]


def test_drift_status_rules():
    days = [k * 30 * 86400 for k in range(13)]
    s = lambda vals: drift.status(vals, days[-len(vals):], days[-1])
    assert s([0] * 6 + [0, 0, 0, 2, 3, 4, 5])["status"] == "new"
    assert s([10] * 7 + [10, 11, 11, 12, 12, 12])["status"] == "stable"  # +2: below 3 imports
    assert s([100] * 7 + [100, 105, 108, 109, 110, 111])["status"] == "growing"  # +11 and +11 %
    assert s([30] * 7 + [30, 28, 26, 25, 24, 22])["status"] == "shrinking"
    assert s([5, 0, 0, 4, 4, 4, 4])["since"] == days[-4] and not s([5, 0, 0, 4, 4, 4, 4])["before_window"]
    assert drift.status([7], [0], 0)["status"] is None  # no history


def test_drift_resolved_and_repo_metrics():
    from collections import Counter
    snaps = [{"sha": f"s{k}", "date": k} for k in range(4)]
    bys = [Counter({("a", "b"): 20, ("b", "a"): 5}), Counter({("a", "b"): 21, ("b", "a"): 4}),
           Counter({("a", "b"): 22}), Counter({("a", "b"): 22, ("c", "a"): 1})]
    home = {"a": 0, "b": 1, "c": 2}
    gone, total = drift.resolved(snaps, bys, home)
    assert total == 1 and gone[0]["from"] == "b" and gone[0]["to"] == "a" and gone[0]["peak"] == 5
    assert (gone[0]["last_sha"], gone[0]["gone_sha"], gone[0]["main_now"]) == ("s1", "s2", 22)
    m = drift.repo_metrics(bys[0], bys[-1], home)  # main direction a -> b (at HEAD): the 5 imports b -> a go against it
    assert m == {"cross": 25, "against": 5, "share": 0.2, "mutual": 1}
    assert drift.repo_metrics(bys[0], bys[-1], {"a": 0, "b": 0})["cross"] == 0  # same domain: not counted


def test_module_keyer_places_old_paths_like_module_keys():
    paths = [f"src/Core/{m}/{s}/F{k}.php" for m in ("Checkout", "Content", "System", "Framework") for s in ("A", "B", "C") for k in range(4)]
    paths += [f"src/Core/Checkout/Top{k}.php" for k in range(2)] + [f"src/Storefront/Page/P{k}.php" for k in range(6)]
    mod = module_keys(paths, max_share=0.2)
    keyer = ModuleKeyer(mod)
    assert all(keyer.derive(p) == m for p, m in mod.items())  # the same module as module_keys gives
    assert mod["src/Core/Checkout/A/F0.php"] == "Checkout/A" and mod["src/Core/Checkout/Top0.php"] == "Checkout"
    assert keyer.key("src/Core/Checkout/A/Old/X.php") == "Checkout/A"  # a removed subfolder of an existing module
    assert keyer.key("src/Core/Checkout/New.php") == "Checkout"
    assert keyer.key("src/Core/Checkout/Gone/X.php") is None  # a module that does not exist any more
    assert keyer.key("src/Core/Legacy/X.php") is None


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


# ---------------------------------------------------------------------------------------------- extended search

def test_split_ranked_keeps_overflow_past_per_kind():
    found = [{"kind": "back", "title": f"t{k}", "score": float(20 - k), "impact": {"score": float(20 - k)}} for k in range(11)]
    primary, overflow = detect.split_ranked(found, per_kind=8)
    assert len(primary) == 8 and len(overflow) == 3
    assert [c["id"] for c in primary] == [f"back-{k}" for k in range(1, 9)]
    assert [c["title"] for c in overflow] == ["t8", "t9", "t10"]


def test_expanded_back_finds_asymmetric_internal_leak(tmp_path):
    # app imports 12 core classes; core imports 1 internal app class (below MIN_BACK_IMPORTS = 3, but 1 vs 12)
    files = {}
    for i in range(6):
        files[f"src/core/Core{i}.java"] = _java("core", f"Core{i}", [f"core.Core{(i + 1) % 6}"] + (["app.App0"] if i == 0 else []))
        files[f"src/app/App{i}.java"] = _java("app", f"App{i}", [f"app.App{(i + 1) % 6}", f"core.Core{i}", f"core.Core{(i + 1) % 6}"])
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    _commit(tmp_path, files, "init", "2026-01-15T12:00:00Z")
    ctx = _run(tmp_path)
    assert not any(c["kind"] == "back" for c in ctx.candidates)
    extra = detect.expand(ctx, ctx.candidates)
    back = [c for c in extra if c["kind"] == "back"]
    assert len(back) == 1 and back[0]["modules"] == ["core", "app"] and back[0]["expanded"] is True
    assert back[0]["directions"][0]["imports"] == 1 and back[0]["directions"][1]["imports"] == 12


def test_judge_extends_search_when_fewer_than_top_survive(tmp_path, monkeypatch):
    ctx = _run(_repo(tmp_path))
    assert len(ctx.candidates) == 1
    base = dict(ctx.candidates[0])
    # add 2 overflow candidates with distinct impact scores; initial candidate will be discarded
    ov1 = {**base, "title": "ov-keep", "impact": {"score": 40.0, "files": 2, "changes": 2, "imports": 2, "internal": 2, "reason": "r"}}
    ov2 = {**base, "title": "ov-drop", "impact": {"score": 30.0, "files": 2, "changes": 2, "imports": 2, "internal": 2, "reason": "r"}}
    fb1 = {**base, "title": "fb-keep", "impact": {"score": 50.0, "files": 2, "changes": 2, "imports": 2, "internal": 2, "reason": "r"}, "expanded": True}
    ctx.overflow = [ov1, ov2]
    ctx.offline = False

    ev = [{"file": "src/billing/Invoice0.java", "line": 2, "quote": "import shop.orders.Order0;", "shows": "proof"}]
    # decisions keyed by impact score in the first-pass claim title
    decisions = {"ov-keep": ("confirm", "likely_violation"), "fb-keep": ("confirm", "likely_violation")}
    expand_calls = []

    class FakeLlm:
        def __init__(self, *a, **kw):
            self.model, self.client = "fake", object()

        def ask(self, system, user, schema):
            return judge.Overview(verdict="likely_violation", title="first", explanation="e", suggested_fix="f")

        def agent(self, system, user, tools, run_tool, schema, max_turns=8):
            for tag, (dec, verd) in decisions.items():
                if f'"{tag}"' in user:
                    return _review(dec, verd, ev)
            return _review("discard", "intended", ev)

        def stats(self):
            return {"model": "fake", "calls": 1, "cached": 0, "cost_usd": 0.0}

    ov1["modules"] = ["ov-keep", "orders"]
    ov2["modules"] = ["ov-drop", "orders"]
    fb1["modules"] = ["fb-keep", "orders"]
    monkeypatch.setattr(judge, "Llm", FakeLlm)
    monkeypatch.setattr(detect, "expand", lambda c, seen: expand_calls.append(len(seen)) or [fb1])

    judge.run(ctx)
    assert expand_calls == [3]  # 1 initial + 2 overflow already seen
    # only the 2 confirmed extended candidates survive, ordered by impact (50.0 before 40.0)
    assert [i["modules"][0] for i in ctx.issues] == ["fb-keep", "ov-keep"]
    assert len(ctx.discarded) == 2
    assert ctx.expand_stats == {"overflow_available": 2, "overflow_reviewed": 2, "fallback_found": 1, "fallback_reviewed": 1, "kept": 2}


def test_judge_skips_extension_when_top_already_found(tmp_path, monkeypatch):
    ctx = _run(_repo(tmp_path))
    base = dict(ctx.candidates[0])
    ctx.candidates = [{**base, "id": f"misplaced-{k}", "modules": [f"m{k}", "orders"],
                       "impact": {"score": float(100 - k), "files": 2, "changes": 2, "imports": 2, "internal": 2, "reason": "r"}}
                      for k in range(1, 6)]
    ctx.overflow = [{**base, "modules": ["ov", "orders"]}]
    ctx.offline = False
    ev = [{"file": "src/billing/Invoice0.java", "line": 2, "quote": "import shop.orders.Order0;", "shows": "proof"}]

    class FakeLlm:
        def __init__(self, *a, **kw):
            self.model, self.client = "fake", object()

        def ask(self, system, user, schema):
            return judge.Overview(verdict="likely_violation", title="first", explanation="e", suggested_fix="f")

        def agent(self, system, user, tools, run_tool, schema, max_turns=8):
            assert '"ov"' not in user
            return _review("confirm", "likely_violation", ev)

        def stats(self):
            return {"model": "fake", "calls": 1, "cached": 0, "cost_usd": 0.0}

    monkeypatch.setattr(judge, "Llm", FakeLlm)
    monkeypatch.setattr(detect, "expand", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not expand")))

    judge.run(ctx)
    assert len(ctx.issues) == 5 and ctx.expand_stats == {}


# ---------------------------------------------------------------------------------------------- detector & judge upgrades


def test_across_domains_is_symmetric():
    assert detect.across_domains("a", "b", {"a": 1}) is False
    assert detect.across_domains("b", "a", {"a": 1}) is False
    assert detect.across_domains("a", "b", {"a": 1, "b": 2}) is True
    assert detect.across_domains("a", "b", {"a": 1, "b": 1}) is False


def test_typescript_import_type_does_not_trigger_back(tmp_path):
    files = {}
    for i in range(4):
        files[f"packages/a/src/A{i}.ts"] = (
            f"import {{ A{(i + 1) % 4} }} from './A{(i + 1) % 4}';\n"
            f"import {{ B{i} }} from '../../b/src/B{i}';\n"
            f"export const A{i} = B{i};\n"
        )
        # b only uses `import type` back to a (zero runtime coupling)
        files[f"packages/b/src/B{i}.ts"] = (
            f"import {{ B{(i + 1) % 4} }} from './B{(i + 1) % 4}';\n"
            f"import type {{ A{i} }} from '../../a/src/A{i}';\n"
            f"export const B{i} = {i};\n"
        )
    files["packages/a/package.json"] = '{"name": "@demo/pkg-a"}'
    files["packages/b/package.json"] = '{"name": "@demo/pkg-b"}'
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    _commit(tmp_path, files, "init", "2026-01-15T12:00:00Z")
    ctx = _run(tmp_path)
    # Declared package.json workspace names are used
    assert ctx.clustering.module_of["packages/a/src/A0.ts"] == "pkg-a"
    assert ctx.clustering.module_of["packages/b/src/B0.ts"] == "pkg-b"
    # Type-only edges have kind="type" and do not create a `back` violation
    b_to_a = [e for e in ctx.edges if "/b/" in e.src and "/a/" in e.dst]
    assert b_to_a and all(e.kind == "type" for e in b_to_a)
    assert not any(c["kind"] == "back" for c in ctx.candidates)


def test_back_separates_languages_no_phantom_cycle(tmp_path):
    # Java has only alpha -> beta; TypeScript has only beta -> alpha.
    # Same-named folders stay one module, but neither language has a cycle!
    files = {}
    for i in range(5):
        files[f"src/main/java/app/alpha/Alpha{i}.java"] = _java("alpha", f"Alpha{i}", [f"alpha.Alpha{(i + 1) % 5}", f"beta.Beta{i}"])
        files[f"src/main/java/app/beta/Beta{i}.java"] = _java("beta", f"Beta{i}", [f"beta.Beta{(i + 1) % 5}"])
        files[f"src/main/webapp/alpha/a{i}.ts"] = f"export const a{i} = {i};\n"
        files[f"src/main/webapp/beta/b{i}.ts"] = f"import {{ a{i} }} from '../alpha/a{i}';\nexport const b{i} = a{i};\n"
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    _commit(tmp_path, files, "init", "2026-01-15T12:00:00Z")
    ctx = _run(tmp_path)
    assert ctx.clustering.module_of["src/main/java/app/alpha/Alpha0.java"] == "alpha"
    assert ctx.clustering.module_of["src/main/webapp/alpha/a0.ts"] == "alpha"
    assert not any(c["kind"] == "back" for c in ctx.candidates)


def test_scattered_ignores_clean_layered_dag(tmp_path):
    # Clean 3-layer vertical slice: ui -> service -> db (co-changed together, strictly acyclic)
    files = {}
    for i in range(4):
        files[f"src/db/Db{i}.java"] = _java("db", f"Db{i}", [f"db.Db{(i + 1) % 4}"])
        files[f"src/service/Svc{i}.java"] = _java("service", f"Svc{i}", [f"db.Db{i}", f"db.Db{(i + 1) % 4}"])
        files[f"src/ui/Ui{i}.java"] = _java("ui", f"Ui{i}", [f"service.Svc{i}", f"service.Svc{(i + 1) % 4}"])
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    _commit(tmp_path, files, "init", "2026-01-15T12:00:00Z")
    for k in range(4):
        touched = {p: t + f"// edit {k}\n" for p, t in files.items()}
        _commit(tmp_path, touched, f"feature {k}", f"2026-02-0{k + 1}T12:00:00Z")
    ctx = _run(tmp_path)
    assert not any(c["kind"] == "scattered" for c in ctx.candidates)


def test_detects_pure_three_module_cycle(tmp_path):
    # Three distinct domains with dense internal coupling: alpha -> beta (6), beta -> gamma (6), gamma -> alpha (3).
    # No 2-node cycles exist, so `back` finds nothing, but `multi_hop_cycles` catches the 3-module cycle.
    files = {}
    for i in range(8):
        a_int = [f"alpha.A{(i + d) % 8}" for d in (1, 2, 3)]
        b_int = [f"beta.B{(i + d) % 8}" for d in (1, 2, 3)]
        c_int = [f"gamma.C{(i + d) % 8}" for d in (1, 2, 3)]
        files[f"src/alpha/A{i}.java"] = _java("alpha", f"A{i}", a_int + ([f"beta.B{i}"] if i < 6 else []))
        files[f"src/beta/B{i}.java"] = _java("beta", f"B{i}", b_int + ([f"gamma.C{i}"] if i < 6 else []))
        files[f"src/gamma/C{i}.java"] = _java("gamma", f"C{i}", c_int + ([f"alpha.A{i}"] if i < 3 else []))
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    _commit(tmp_path, files, "init", "2026-01-15T12:00:00Z")
    ctx = _run(tmp_path)
    assert not any(c["kind"] == "back" for c in ctx.candidates)
    cyc = [c for c in ctx.candidates if c["kind"] == "scattered" and set(c["modules"]) == {"alpha", "beta", "gamma"}]
    assert cyc
    # Weakest leg (gamma -> alpha, 3 imports) is marked role='back' as the cycle-closing edge
    assert cyc[0]["directions"][0]["from"] == "gamma" and cyc[0]["directions"][0]["to"] == "alpha"
    assert cyc[0]["directions"][0]["role"] == "back"


def test_recompute_impact_and_branch_and_bound_judge(tmp_path, monkeypatch):
    ctx = _run(_repo(tmp_path))
    base = dict(ctx.candidates[0])
    # 7 candidates descending by impact: 100, 90, 80, 70, 60, 50, 40
    # Candidate #1 gets narrowed (Order0..Order6 inherent, only Order7 easy_to_move) so its impact drops below 50;
    # branch-and-bound must therefore review #6 (impact 50) but NOT #7 (impact 40 < floor after #6 survives).
    ctx.candidates = []
    for k, sc in enumerate((100.0, 90.0, 80.0, 70.0, 60.0, 50.0, 40.0), start=1):
        c = {**base, "id": f"misplaced-{k}", "modules": [f"m{k}", "orders"],
             "impact": {"score": sc, "files": 10, "changes": 10, "imports": 16, "internal": 16, "reason": "r"}}
        ctx.candidates.append(c)
    ctx.offline = False

    ev = [{"file": "src/billing/Invoice0.java", "line": 2, "quote": "import shop.orders.Order0;", "shows": "proof"}]
    reviewed_tags = []

    class FakeLlm:
        def __init__(self, *a, **kw):
            self.model, self.client = "fake", object()

        def ask(self, system, user, schema):
            raise AssertionError("facts-only first pass should not run when code review is enabled")

        def agent(self, system, user, tools, run_tool, schema, max_turns=8):
            for k in range(1, 8):
                if f'"m{k}"' in user:
                    reviewed_tags.append(k)
                    if k == 1:
                        targets = [judge.TargetAssessment(target=f"Order{j}", assessment="inherent_to_design", reason="r", change="Keep")
                                   for j in range(7)] + [
                                   judge.TargetAssessment(target="Order7", assessment="easy_to_move", reason="r", change="Move")]
                        return judge.Review(
                            evidence=ev, reason="narrowed", decision="revise", verdict="likely_violation",
                            title="narrowed", explanation="e", suggested_fix="f",
                            analysis=judge.DetailAnswer(summary="s", expected_direction="d", targets=targets,
                                                        start_with="Invoice0.java", steps=["a"], done_when="w", worth_it="w", caveats=""),
                        )
                    return _review("confirm", "likely_violation", ev)
            return _review("discard", "intended", ev)

        def stats(self):
            return {"model": "fake", "calls": len(reviewed_tags), "cached": 0, "cost_usd": 0.0}

    monkeypatch.setattr(judge, "Llm", FakeLlm)
    judge.run(ctx)
    # Candidate #1's impact was recomputed down from 100.0 (only Order7 kept: 2 imports connecting 3 files)
    c1 = next(c for c in ctx.candidates if c["id"] == "misplaced-1")
    assert c1["impact"]["original_score"] == 100.0 and c1["impact"]["score"] < 20.0
    # Candidate #6 (initial 50.0) was reviewed because #1 dropped; #7 (initial 40.0 <= 50.0 floor) was skipped!
    assert 6 in reviewed_tags and 7 not in reviewed_tags
    assert [i["id"] for i in ctx.issues] == ["misplaced-2", "misplaced-3", "misplaced-4", "misplaced-5", "misplaced-6"]


def test_declared_modules_pom_and_php_package():
    paths = [
        "server-spi/src/main/java/org/acme/Spi.java",
        "services/src/main/java/org/acme/protocol/P0.java",
        "services/src/main/java/org/acme/protocol/P1.java",
        "services/src/main/java/org/acme/resources/R0.java",
        "services/src/main/java/org/acme/resources/R1.java",
        "services/src/main/java/org/acme/auth/A0.java",
        "services/src/main/java/org/acme/auth/A1.java",
    ]
    aux = {
        "server-spi/pom.xml": "<project><parent><artifactId>acme-parent</artifactId></parent><artifactId>acme-server-spi</artifactId></project>",
        "services/pom.xml": "<project><parent><artifactId>acme-parent</artifactId></parent><artifactId>acme-services</artifactId></project>",
    }
    roots = {}
    mod = module_keys(paths, max_share=0.5, aux=aux, _out_roots=roots)
    assert mod["server-spi/src/main/java/org/acme/Spi.java"] == "server-spi"
    # Oversized `services` (>50% of files, >=3 subfolders) splits one level deeper beneath the declared root
    assert mod["services/src/main/java/org/acme/protocol/P0.java"] == "services/protocol"
    assert mod["services/src/main/java/org/acme/resources/R0.java"] == "services/resources"
    keyer = ModuleKeyer(mod, roots)
    assert keyer.derive("server-spi/src/main/java/org/acme/Old.java") == "server-spi"
    assert keyer.derive("services/src/main/java/org/acme/protocol/Old.java") == "services/protocol"


def test_bottom_up_target_verdicts_stabilize_mixed_cases(tmp_path):
    ctx = _run(_repo(tmp_path))
    tools = Tools(ctx.repo, ctx.sha, ctx.tree)
    ev = [{"file": "src/billing/Invoice0.java", "line": 2, "quote": "import shop.orders.Order0;", "shows": "proof"}]

    def make_review(decision, verdict, targets):
        return judge.Review(
            evidence=ev, reason="r", decision=decision, verdict=verdict, title="t", explanation="e", suggested_fix="f",
            analysis=judge.DetailAnswer(summary="s", expected_direction="d", targets=targets,
                                        start_with="Invoice0.java", steps=["a"], done_when="w", worth_it="w", caveats=""),
        )

    # 1. Mixed targets (1 inherent + 1 easy_to_move): kept as `revise` even if LLM wobbled to `discard`/`intended`
    mixed_issue = dict(ctx.candidates[0])
    mixed_rev = make_review("discard", "intended", [
        judge.TargetAssessment(target="Order0", assessment="inherent_to_design", reason="ok", change="Keep"),
        judge.TargetAssessment(target="Order1", assessment="easy_to_move", reason="leak", change="Move"),
    ])
    judge.apply_review(mixed_issue, mixed_rev, tools, ctx=ctx)
    assert mixed_issue["review"]["decision"] == "revise"
    assert not mixed_issue.get("discarded")
    assert mixed_issue["verdict"] == "likely_violation"
    assert mixed_issue["impact"]["original_score"] == 20.0 and mixed_issue["impact"]["score"] < 20.0

    # 2. All targets `inherent_to_design`: forced `discard` even if LLM returned `confirm`/`likely_violation`
    all_inh = dict(ctx.candidates[0])
    inh_rev = make_review("confirm", "likely_violation", [
        judge.TargetAssessment(target="Order0", assessment="inherent_to_design", reason="ok", change="Keep"),
        judge.TargetAssessment(target="Order1", assessment="inherent_to_design", reason="ok", change="Keep"),
    ])
    judge.apply_review(all_inh, inh_rev, tools, ctx=ctx)
    assert all_inh["review"]["decision"] == "discard" and all_inh["discarded"] is True

    # 3. All targets violating: `confirm`
    all_bad = dict(ctx.candidates[0])
    bad_rev = make_review("revise", "likely_violation", [
        judge.TargetAssessment(target="Order0", assessment="easy_to_move", reason="leak", change="Move"),
        judge.TargetAssessment(target="Order1", assessment="needs_refactoring", reason="leak", change="Split"),
    ])
    judge.apply_review(all_bad, bad_rev, tools, ctx=ctx)
    assert all_bad["review"]["decision"] == "confirm" and not all_bad.get("discarded")


