from codejudge.findings import percentiles
from codejudge.history import _split_rename
from codejudge.judge.prompts import Excerpt
from codejudge.judge.run import verify_claim
from codejudge.judge.schema import Claim
from codejudge.parse.java import parse_java
from codejudge.parse.resolve import TsResolver, _load_jsonc, resolve_java
from codejudge.parse.ts import parse_ts


def test_split_rename_variants():
    assert _split_rename("a/b.java") == (None, "a/b.java")
    assert _split_rename("src/{old => new}/X.java") == ("src/old/X.java", "src/new/X.java")
    assert _split_rename("src/{ => sub}/X.java") == ("src/X.java", "src/sub/X.java")
    assert _split_rename("a.java => b.java") == ("a.java", "b.java")


def test_percentiles_ties_share_value():
    p = percentiles({"a": 1, "b": 1, "c": 5, "d": 9})
    assert p["a"] == p["b"] < p["c"] < p["d"]


def test_jsonc_comments_and_trailing_commas():
    cfg = _load_jsonc('{ // c\n "compilerOptions": { "paths": { "app/*": ["./src/app/*"], }, /* x */ } }')
    assert cfg["compilerOptions"]["paths"]["app/*"] == ["./src/app/*"]


def test_ts_resolver_alias_relative_and_index():
    paths = {"src/app/core/a.service.ts", "src/app/shared/index.ts", "src/app/feature/b.ts"}
    r = TsResolver(paths, {"tsconfig.json": '{"compilerOptions": {"paths": {"app/*": ["./src/app/*"]}}}'}, {})
    assert r.resolve("src/app/feature/b.ts", "app/core/a.service") == "src/app/core/a.service.ts"
    assert r.resolve("src/app/feature/b.ts", "../shared") == "src/app/shared/index.ts"
    assert r.resolve("src/app/feature/b.ts", "@angular/core") is None


def test_java_same_package_and_import_edges():
    a = parse_java("p/A.java", b"package p;\nimport q.C;\nclass A { B b; void f(){ if (x && y) {} } }")
    b = parse_java("p/B.java", b"package p;\nclass B {}")
    c = parse_java("q/C.java", b"package q;\npublic class C {}")
    edges = {(e.src, e.dst, e.kind) for e in resolve_java({f.path: f for f in (a, b, c)})}
    assert ("p/A.java", "q/C.java", "import") in edges
    assert ("p/A.java", "p/B.java", "package") in edges
    assert a.functions[0].ccn == 3  # if + &&


def test_ts_complexity_attributed_to_named_function():
    f = parse_ts("x.ts", b"export class K {\n  m(a) { return a ? 1 : (a ?? 2); }\n}\nconst g = (z) => { if (z) {} };")
    by_name = {fn.name: fn.ccn for fn in f.functions}
    assert by_name["K.m"] == 3 and by_name["g"] == 2


def test_claim_grounding_requires_shown_lines_and_verbatim_quote():
    src = {"a.ts": ["line one", "const answer = 42;", "line three"]}
    shown = [Excerpt("a.ts", 1, 2)]
    ok = Claim(claim="c", file="a.ts", start=2, end=2, quote="answer = 42")
    assert verify_claim(ok, shown, src)
    assert not verify_claim(ok.model_copy(update={"quote": "answer = 43"}), shown, src)
    assert not verify_claim(ok.model_copy(update={"start": 3, "end": 3, "quote": "line three"}), shown, src)
