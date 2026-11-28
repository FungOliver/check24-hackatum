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
