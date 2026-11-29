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
    with pytest.raises(RuntimeError, match="Java and TypeScript"):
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


def test_invalid_name_is_refused(repo, tmp_path):
    with pytest.raises(RuntimeError, match="Invalid"):
        beforeafter.run("../evil", repo, llm=False, out_root=tmp_path)
