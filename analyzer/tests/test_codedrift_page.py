"""The code drift page's analysis (domains.beforeafter): a codedrift config derived from the paths, run on request."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from domains import beforeafter


def _git(repo: Path, *args: str, date: str | None = None) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "Dev", "GIT_AUTHOR_EMAIL": "dev@example.com", "GIT_COMMITTER_NAME": "Dev",
           "GIT_COMMITTER_EMAIL": "dev@example.com"}
    if date:
        env |= {"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    subprocess.run(["git", "-C", str(repo), *args], env=env, capture_output=True, check=True)


def _java(pkg: str, cls: str, imports: list[str], branches: int = 1) -> str:
    imp = "\n".join(f"import {i};" for i in imports)
    ifs = "\n".join(f"        if (x == {k}) {{ t += {k}; }}" for k in range(branches))
    return f"package {pkg};\n{imp}\npublic class {cls} {{\n    int f(int x) {{\n        int t = 0;\n{ifs}\n        return t;\n    }}\n}}\n"


def _commit(repo: Path, files: dict[str, str], msg: str, date: str) -> None:
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", msg, date=date)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """billing and shipping in Java, before and after March 2025; after the cutoff shipping starts to use billing,
    an AI-marked commit adds a module, and a test file (out of scope) is added."""
    r = tmp_path / "shop"
    r.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    J = "src/main/java/shop"
    _commit(r, {f"{J}/billing/Invoice.java": _java("shop.billing", "Invoice", [], 3),
                f"{J}/billing/Tax.java": _java("shop.billing", "Tax", ["shop.billing.Invoice"]),
                f"{J}/shipping/Parcel.java": _java("shop.shipping", "Parcel", [], 2),
                f"{J}/shipping/Route.java": _java("shop.shipping", "Route", ["shop.shipping.Parcel"])},
            "feat: shop", "2024-05-01T10:00:00Z")
    for k, day in enumerate(["2024-07-01", "2024-09-01", "2024-11-01", "2025-01-15"], 1):
        _commit(r, {f"{J}/billing/Invoice.java": _java("shop.billing", "Invoice", [], 3 + k)}, "fix: invoice rounding", f"{day}T10:00:00Z")
    _commit(r, {f"{J}/shipping/Route.java": _java("shop.shipping", "Route", ["shop.shipping.Parcel", "shop.billing.Invoice"])},
            "feat: route pricing", "2025-05-01T10:00:00Z")
    _commit(r, {f"{J}/returns/Refund.java": _java("shop.returns", "Refund", ["shop.billing.Invoice"]),
                f"{J}/returns/RefundTest.java": _java("shop.returns", "RefundTest", [])},
            "feat: refunds\n\nCo-authored-by: Claude <noreply@anthropic.com>", "2025-08-01T10:00:00Z")
    return r


def test_derived_config_uses_folder_modules_and_scope(repo, monkeypatch):
    monkeypatch.setattr(beforeafter, "MIN_FILES", 1)
    cfg = beforeafter.config_for("shop-test-no-yaml", repo)
    assert isinstance(cfg, beforeafter.AutoConfig)
    assert cfg.module_of("src/main/java/shop/billing/Invoice.java") == ("java/billing", "java", None)
    assert cfg.in_scope("src/main/java/shop/returns/Refund.java")
    assert not cfg.in_scope("src/main/java/shop/returns/RefundTest.java")  # tests are out, as in the domain analysis
    assert not cfg.in_scope("README.md")


def test_too_little_code_or_no_history_is_a_clear_error(repo, tmp_path):
    with pytest.raises(RuntimeError, match="Java, TypeScript, PHP and Python"):
        beforeafter.config_for("shop-test-no-yaml", repo)  # 5 files < MIN_FILES
    young = tmp_path / "young"
    young.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(young)], check=True)
    _commit(young, {"src/A.java": _java("a", "A", [])}, "init", "2025-06-01T10:00:00Z")
    with pytest.raises(RuntimeError, match="no commit before March 2025"):
        beforeafter.config_for("young-test-no-yaml", young)


def test_run_writes_page_data(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(beforeafter, "MIN_FILES", 1)
    stages = []
    out = beforeafter.run("shop-test-no-yaml", repo, llm=False, out_root=tmp_path / "out", on_stage=stages.append, log=lambda m: None)
    assert stages == ["history", "before", "after", "compare", "write"]  # no judge stage without the LLM
    d = json.loads((out / "drift.json").read_text())
    assert d["meta"]["scope"] == {"config": "auto", "languages": ["Java"], "sides": ["java"]}
    assert d["meta"]["before"]["commit_date"] < "2025-03-01" <= d["meta"]["after"]["commit_date"]
    mods = {m["id"]: m["status"] for m in d["graph_diff"]["modules"]}
    assert mods["java/returns"] == "added" and mods["java/billing"] == "persisting"
    assert d["ai_risk"]["ai"]["commits"] == 1
    assert d["verdict"]["source"] == "deterministic"


def _py(imports: list[str], branches: int = 1) -> str:
    imp = "\n".join(imports)
    ifs = "\n".join(f"    if x == {k}:\n        t += {k}" for k in range(branches))
    return f"{imp}\n\n\ndef f(x):\n    t = 0\n{ifs}\n    return t\n"


def test_python_repo_is_compared_through_the_domain_plugin(tmp_path, monkeypatch):
    """Python is read by the domain analysis' plugin: folder modules, resolved imports and function complexity."""
    monkeypatch.setattr(beforeafter, "MIN_FILES", 1)
    r = tmp_path / "pyshop"
    r.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    _commit(r, {"shop/billing/invoice.py": _py([], 3), "shop/billing/tax.py": _py(["from .invoice import f"]),
                "shop/shipping/parcel.py": _py([], 2), "shop/shipping/route.py": _py(["from shop.shipping import parcel"])},
            "feat: shop", "2024-05-01T10:00:00Z")
    for k, day in enumerate(["2024-07-01", "2024-09-01", "2024-11-01"], 1):
        _commit(r, {"shop/billing/invoice.py": _py([], 3 + k)}, "fix: invoice rounding", f"{day}T10:00:00Z")
    _commit(r, {"shop/shipping/route.py": _py(["from shop.shipping import parcel", "from shop.billing.invoice import f"], 4),
                "shop/returns/refund.py": _py(["import shop.billing.invoice"])},
            "feat: route pricing and refunds", "2025-05-01T10:00:00Z")

    cfg = beforeafter.config_for("pyshop-test-no-yaml", r)
    assert cfg.module_of("shop/billing/invoice.py") == ("python/billing", "python", None)
    assert [h.name for h in cfg.language_hooks()] == ["php", "python"]
    out = beforeafter.run("pyshop-test-no-yaml", r, llm=False, out_root=tmp_path / "out", log=lambda m: None)
    d = json.loads((out / "drift.json").read_text())
    assert d["meta"]["scope"] == {"config": "auto", "languages": ["Python"], "sides": ["python"]}
    mods = {m["id"]: m["status"] for m in d["graph_diff"]["modules"]}
    assert mods["python/returns"] == "added" and mods["python/billing"] == "persisting"
    edges = {(e["source"], e["target"]): e["status"] for e in d["graph_diff"]["module_edges"]}
    assert edges[("python/shipping", "python/billing")] == "added" and edges[("python/returns", "python/billing")] == "added"


def test_php_and_python_function_complexity():
    php, py = (beforeafter.PluginLanguage(p) for p in beforeafter._plugin_languages())
    pf = php.parse("src/Billing/Invoice.php", b"""<?php
namespace Shop\\Billing;
use Shop\\Shipping\\Parcel;
class Invoice {
    public function total($a, $b) {
        if ($a && $b) { return 1; } elseif ($b ?? null) { return 2; }
        foreach ($a as $x) { $y = $x ? 1 : 2; }
        return match($a) { 1 => 'a', default => 'c' };
    }
}
""")
    assert pf.lang == "php" and pf.facts.imports == ["Shop\\Shipping\\Parcel"]
    assert [(t.name, t.top_level) for t in pf.types] == [("Invoice", True)]
    assert [(f.name, f.ccn) for f in pf.functions] == [("Invoice.total", 8)]  # if && elseif ?? foreach ?: match-arm
    pf = py.parse("shop/invoice.py", b"""class Invoice:
    def total(self, xs):
        if xs and self.ok:
            return [y for y in xs if y]
        match xs:
            case 1: pass
            case _: pass
""")
    assert [(f.name, f.ccn) for f in pf.functions] == [("Invoice.total", 7)]  # if and for-in if-clause case case


def test_invalid_name_is_refused(repo, tmp_path):
    with pytest.raises(RuntimeError, match="Invalid"):
        beforeafter.run("../evil", repo, llm=False, out_root=tmp_path)


def test_custom_cutoff_writes_separate_dir_and_updates_verdict(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(beforeafter, "MIN_FILES", 1)
    assert beforeafter.out_dir_name("shop", "2025-03-01") == "shop"
    assert beforeafter.out_dir_name("shop", "2025-06-01") == "shop--2025-06-01"
    assert beforeafter.format_cutoff("2025-06-01") == "June 2025"
    assert beforeafter.format_cutoff("2025-06-15") == "Jun 15, 2025"

    out = beforeafter.run("shop-test-no-yaml", repo, cutoff="2025-06-01", llm=False, out_root=tmp_path / "out", log=lambda m: None)
    assert out.name == "shop-test-no-yaml--2025-06-01"
    d = json.loads((out / "drift.json").read_text())
    assert d["meta"]["cutoff"] == "2025-06-01T00:00:00Z"
    assert d["meta"]["before"]["commit_date"] == "2025-05-01"
    assert d["meta"]["after"]["commit_date"] == "2025-08-01"
    assert "March 2025" not in d["verdict"]["headline"]

    with pytest.raises(RuntimeError, match="no commit after"):
        beforeafter.config_for("shop-test-no-yaml", repo, cutoff="2026-01-01")
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        beforeafter.parse_cutoff("not-a-date")


def test_server_model_and_codedrift_cutoff_endpoints(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from domains import llm, server

    out_dir = tmp_path / "out"
    work_dir = tmp_path / "work"
    cd_out = out_dir / "codedrift"
    out_dir.mkdir()
    work_dir.mkdir()
    (work_dir / "demo").mkdir()
    (out_dir / "demo.json").write_text(json.dumps({
        "name": "demo", "url": "https://github.com/acme/demo",
        "stats": {"llm": {"model": "claude-sonnet-5-5", "review": {"model": "claude-sonnet-5-5"}}},
    }))

    monkeypatch.setattr(server, "OUT_DIR", out_dir)
    monkeypatch.setattr(server, "WORK", work_dir)
    monkeypatch.setattr(beforeafter, "OUT", cd_out)
    monkeypatch.setattr(server, "_remote", lambda _p: "https://github.com/acme/demo")
    # keep background workers from executing real pipelines during endpoint contract tests
    monkeypatch.setattr(server.Jobs, "work", lambda self, name, job: None)
    monkeypatch.setattr(server.CodeDriftJobs, "work", lambda self, key, job: None)

    client = TestClient(server.create_app())

    r = client.get("/api/domains/models")
    assert r.status_code == 200
    assert r.json()["models"] == list(llm.MODELS)

    # unknown model rejected
    assert client.post("/api/domains/analyze", json={"url": "acme/demo", "model": "unknown-model"}).status_code == 400

    # same model as existing report returns done immediately
    r = client.post("/api/domains/analyze", json={"url": "acme/demo", "model": "claude-sonnet-5-5"})
    assert r.status_code == 200
    assert r.json()["existing"] is True and r.json()["model"] == "claude-sonnet-5-5"

    # different model queues a new run instead of reusing existing report
    r = client.post("/api/domains/analyze", json={"url": "acme/demo", "model": "claude-opus-5-5"})
    assert r.status_code == 200
    assert r.json().get("existing") is None
    assert r.json()["model"] == "claude-opus-5-5"

    # codedrift: invalid cutoff / model rejected
    assert client.post("/api/domains/codedrift/demo", json={"cutoff": "bad-date"}).status_code == 400
    assert client.post("/api/domains/codedrift/demo", json={"model": "bad-model"}).status_code == 400
    assert client.get("/api/domains/codedrift/demo?cutoff=bad-date").status_code == 400

    # codedrift: custom cutoff + model accepted and keyed separately from default
    r = client.post("/api/domains/codedrift/demo", json={"cutoff": "2025-06-01", "model": "claude-sonnet-5-5"})
    assert r.status_code == 200
    body = r.json()
    assert body["cutoff"] == "2025-06-01"
    assert body["dir"] == "demo--2025-06-01--claude-sonnet-5-5"
    assert body["model"] == "claude-sonnet-5-5"

    # default cutoff still accepted with empty POST body
    r = client.post("/api/domains/codedrift/demo")
    assert r.status_code == 200
    assert r.json()["cutoff"] == "2025-03-01"
    assert r.json()["dir"] == "demo"

    # saved per-model reports are listed and reused without regenerating
    (out_dir / "demo--claude-opus-5-5.json").write_text(json.dumps({
        "name": "demo", "url": "https://github.com/acme/demo",
        "stats": {"llm": {"model": "claude-opus-5-5", "review": {"model": "claude-opus-5-5"}}},
    }))
    r = client.get("/api/domains/reports/demo")
    assert r.status_code == 200
    assert r.json()["saved_models"] == ["claude-sonnet-5-5", "claude-opus-5-5"]

    r = client.post("/api/domains/analyze", json={"url": "acme/demo", "model": "claude-opus-5-5"})
    assert r.status_code == 200
    assert r.json()["existing"] is True and r.json()["file"] == "demo--claude-opus-5-5.json"


def test_report_preserves_previous_model_file(tmp_path, monkeypatch):
    """Writing a report with a new model preserves an existing `<name>.json` under `<name>--<prev_model>.json`."""
    from types import SimpleNamespace

    from domains.pipelines import Context, report

    out_dir = tmp_path / "out"
    out_dir.mkdir()
    monkeypatch.setattr(report, "OUT_DIR", out_dir)
    (out_dir / "demo.json").write_text(json.dumps({
        "name": "demo", "issues": [{"id": "sonnet-issue"}],
        "stats": {"llm": {"model": "claude-sonnet-5-5", "review": {"model": "claude-sonnet-5-5"}}},
    }))

    ctx = Context(name="demo", repo=tmp_path)
    ctx.sha, ctx.date, ctx.url = "abc1234", 1700000000, "https://github.com/acme/demo"
    ctx.cochange = SimpleNamespace(commits=[], changes={}, window={})
    ctx.clustering = SimpleNamespace(module_of={}, clusters={}, info={})
    ctx.llm_stats = {"model": "claude-opus-5-5", "review": {"model": "claude-opus-5-5"}}
    report.run(ctx)

    assert (out_dir / "demo--claude-sonnet-5-5.json").exists()
    assert json.loads((out_dir / "demo--claude-sonnet-5-5.json").read_text())["issues"] == [{"id": "sonnet-issue"}]
    assert (out_dir / "demo--claude-opus-5-5.json").exists()
    assert report.report_model(json.loads((out_dir / "demo--claude-opus-5-5.json").read_text())) == "claude-opus-5-5"
    assert report.report_model(json.loads((out_dir / "demo.json").read_text())) == "claude-opus-5-5"


def test_server_codedrift_custom_cutoff_end_to_end(repo, tmp_path, monkeypatch):
    """Full round-trip through FastAPI: POST custom cutoff -> worker writes drift.json -> GET serves it under /domains-data."""
    import time

    from fastapi.testclient import TestClient

    from domains import server

    out_dir = tmp_path / "out"
    work_dir = tmp_path / "work"
    out_dir.mkdir()
    work_dir.mkdir()
    (work_dir / "shop-e2e").symlink_to(repo)
    (out_dir / "shop-e2e.json").write_text(json.dumps({"name": "shop-e2e", "url": "https://github.com/acme/shop"}))

    monkeypatch.setattr(beforeafter, "MIN_FILES", 1)
    monkeypatch.setattr(server, "OUT_DIR", out_dir)
    monkeypatch.setattr(server, "WORK", work_dir)
    monkeypatch.setattr(beforeafter, "OUT", out_dir / "codedrift")
    # avoid LLM calls during test
    real_run = beforeafter.run
    monkeypatch.setattr(beforeafter, "run", lambda *a, **kw: real_run(*a, **{**kw, "llm": False, "out_root": out_dir / "codedrift"}))

    client = TestClient(server.create_app())
    r = client.post("/api/domains/codedrift/shop-e2e", json={"cutoff": "2025-06-01"})
    assert r.status_code == 200
    assert r.json()["cutoff"] == "2025-06-01"
    assert r.json()["dir"] == "shop-e2e--2025-06-01"

    for _ in range(100):
        j = client.get("/api/domains/codedrift/shop-e2e?cutoff=2025-06-01").json()
        if j["state"] in ("done", "error"):
            break
        time.sleep(0.05)
    assert j["state"] == "done", j

    data_resp = client.get("/domains-data/codedrift/shop-e2e--2025-06-01/drift.json")
    assert data_resp.status_code == 200
    doc = data_resp.json()
    assert doc["meta"]["cutoff"] == "2025-06-01T00:00:00Z"
    assert doc["meta"]["before"]["commit_date"] == "2025-05-01"
