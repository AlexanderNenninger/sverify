"""The engine facts (`engines/<engine>/facts/*.json`) are well-formed:
each follows `fact.schema.json`, ids are unique and name their files, and the
files, probes and facts they point at exist."""

import json

import pytest

# A dev dependency: the installed wheel's tests go without it.
pytest.importorskip("jsonschema")

from sverify_dev import facts  # noqa: E402

pytestmark = pytest.mark.skipif(
    not facts.SCHEMA.is_file(), reason="engines/ of the repository is not here"
)


def test_facts_are_well_formed():
    docs = facts.load()
    assert len(docs) >= 30
    assert facts.validate(docs) == []


def test_the_facts_agree_with_their_rows():
    """The profiles' rows cite each fact that names them, and a fact is `open` exactly
    when no row cites it (#3608, #3609, #3610)."""
    assert facts.profile_problems(facts.load()) == []


def test_no_table_cites_a_superseded_fact():
    """A Lean table cites the fact that holds at its profile's versions, not one a later
    fact superseded (#3601)."""
    assert facts.superseded_citations(facts.load()) == []


def test_every_decision_is_acted_on():
    """A fact whose status claims a decision is cited by a row, a source or an upstream
    report, not only by the facts and the docs (#3610)."""
    assert facts.uncited_decisions(facts.load()) == []


def test_uncited_decisions_finds_an_uncited_claim():
    """A decided fact no source names is reported; the same fact `open`, or superseded,
    is not."""
    docs = facts.load()
    path, old = next((p, f) for p, f in docs.items() if f["id"] == "duckdb-R1")
    uncited = "duckdb-" + "uncited"  # spelled apart, or this test would cite it
    new = {**old, "id": uncited, "status": "decided"}
    found = facts.uncited_decisions({path: new})
    assert found == [
        f"{path.relative_to(facts.REPO).as_posix()}: {uncited} is decided, "
        "but no row or source cites it"
    ]
    assert facts.uncited_decisions({path: {**new, "status": "open"}}) == []
    assert facts.uncited_decisions({path: {**new, "superseded_by": "duckdb-y"}}) == []
    assert facts.uncited_decisions({path: old}) == []


def test_superseded_citations_finds_a_stale_one():
    """A cited fact superseded at a version the profile was probed at is stale; one
    superseded at a version the profile was not probed at is not."""
    docs = facts.load()
    old = next(f for f in docs.values() if f["id"] == "duckdb-agg-keeps-nulls")

    def superseded(version):
        new = {"id": "duckdb-y", "engine": "duckdb", "engine_version": version}
        return {**docs, facts.ROOT / "y.json": new,
                facts.ROOT / "x.json": {**old, "superseded_by": "duckdb-y"}}  # fmt: skip

    found = facts.superseded_citations(superseded("2.0.1"))
    assert found and all(
        p.endswith("cites duckdb-agg-keeps-nulls, superseded by duckdb-y") for p in found
    )
    assert any(p.startswith("engines/duckdb/Sverify/DuckDB/Tables.lean:") for p in found)
    assert facts.superseded_citations(superseded("9.9.9")) == []


def test_profile_problems_finds_each_disagreement(monkeypatch):
    path = facts.ROOT / "duckdb" / "facts" / "duckdb-x.json"

    def fact(status, *rows, version="2.0.0"):
        return {
            "id": "duckdb-x",
            "engine_version": version,
            "status": status,
            "rows": [{"option": o} for o in rows],
        }

    obs = {(None, "overflow"): {"duckdb-x"}, (None, "rounding"): set()}
    monkeypatch.setattr(facts, "citations", lambda engine, root=facts.ROOT: (obs, {}))
    assert facts.profile_problems({path: fact("decided", "overflow")}) == []
    # Named by the fact, not cited by its row; and `open` though a row cites it.
    assert [
        p.split(": ", 1)[1]
        for p in facts.profile_problems({path: fact("open", "overflow", "rounding")})
    ] == [
        "names - × rounding, whose row cites it not",
        "open, but a row of its profile cites it",
    ]
    # A decision no row acts on; `open` and `no-finding` may go uncited.
    assert facts.profile_problems({path: fact("shimmed", "fp32")})
    assert facts.profile_problems({path: fact("open", "fp32")}) == []
    assert facts.profile_problems({path: fact("no-finding", "fp32")}) == []
    # One spelling of the version, one the profile was probed at (#3619).
    assert facts.profile_problems({path: fact("decided", "overflow", version="py-2.0.0")})


def test_validate_finds_problems(tmp_path):
    root = tmp_path / "engines"
    (root / "duckdb" / "facts").mkdir(parents=True)
    (root / "fact.schema.json").write_text(facts.SCHEMA.read_text())
    (root / "areas.json").write_text(facts.AREAS.read_text())
    fact = {
        "id": "duckdb-X1",
        "engine": "duckdb",
        "engine_version": "2.0.0",
        "title": "t",
        "verdict": "v",
        "area": "integers",
        "description": "d, see duckdb-X9",
        "status": "open",
        "evidence": "probe",
        "options": ["overflow", "no_such_item"],
        "rows": [
            {"group": "int.arith", "option": "overflow", "types": ["i64", "fp64"]},
            {"group": "int.arith", "option": "zero_sign", "types": ["i64"]},
            {"group": "int.mod", "option": "division_type", "types": ["i64"]},
            {"group": "int.mod", "option": "overflow", "types": ["i8"], "evidence": "fuzz"},
            {"group": "int.mod", "option": "division_type", "types": ["i64"]},
        ],
        "provenance": [
            {
                "checked_at": "unknown",
                "method": "docs",
                "checked_by": "a session",
                "evidence": [{"file": "engines/duckdb/replay/missing.json"}],
            }
        ],
        "superseded_by": "duckdb-X2",
    }
    (root / "duckdb" / "facts" / "duckdb-X0.json").write_text(json.dumps(fact))
    bad = dict(fact, id="duckdb-X3", area="geometry")
    (root / "duckdb" / "facts" / "duckdb-X3.json").write_text(json.dumps(bad))
    problems = "\n".join(facts.validate(facts.load(root), root))
    assert "not named after its id" in problems
    assert "no file engines/duckdb/replay/missing.json" in problems
    assert "no fact duckdb-X2" in problems
    assert "names duckdb-X9" in problems
    assert "'geometry' is not one of" in problems
    assert "'no_such_item' is not an item of areas.json" in problems
    assert "evidence is 'probe'; its provenance's strongest is 'docs'" in problems
    assert "int.arith × overflow has no type 'fp64'" in problems
    assert "int.arith × zero_sign is not a row of the choice tables" in problems
    assert "rows name 'division_type', which options lack" in problems
    assert "int.mod × overflow's evidence 'fuzz' is stronger than the fact's" in problems
    assert "rows name int.mod × division_type × i64 twice" in problems


def test_checklist_items_are_unique_and_cover_the_core_options():
    found = facts.checklist()
    items = [i for area in found.values() for i in area]
    assert len(items) == len(set(items))
    assert len(found) == 15
    assert found["execution"][0] == "evaluation_order"
    areas = json.loads(facts.AREAS.read_text())["areas"]
    options = [i["id"] for a in areas for i in a["items"] if i["kind"] == "option"]
    assert len(options) == 43


def test_coverage_lists_facts_per_item(tmp_path):
    root = tmp_path / "engines"
    (root / "polars" / "facts").mkdir(parents=True)
    (root / "areas.json").write_text(facts.AREAS.read_text())
    docs = {
        root / "polars" / "facts" / "polars-a.json": {
            "id": "polars-a", "engine": "polars", "options": ["overflow", "zero_sign"],
            "evidence": "source",
            "rows": [
                {"group": "int.arith", "option": "overflow", "types": ["i64"]},
                {"group": "int.arith", "option": "overflow", "types": ["i32"], "evidence": "docs"},
            ],
        },
        root / "polars" / "facts" / "polars-b.json": {
            "id": "polars-b", "engine": "polars", "options": ["overflow"],
            "superseded_by": "polars-a", "evidence": "probe",
            "rows": [{"group": "int.arith", "option": "overflow", "types": ["i8"]}],
        },
        root / "duckdb" / "facts" / "duckdb-c.json": {
            "id": "duckdb-c", "engine": "duckdb", "options": ["division_type"]
        },
    }  # fmt: skip
    found = facts.coverage(docs, "polars", root)
    assert found["integers"]["overflow"] == ["polars-a"]
    assert found["doubles"]["zero_sign"] == ["polars-a"]
    assert found["integers"]["division_type"] == []
    text = facts.report(found)
    assert "  division_type: missing" in text
    assert text.endswith("2/75 items covered; gaps in: " + ", ".join(found))
    rows = facts.row_coverage(docs, "polars", root)
    assert rows[("int.arith", "overflow", "i64")] == [("polars-a", "source")]
    assert rows[("int.arith", "overflow", "i8")] == []
    assert ("-", "null_order", "any") in rows
    text = facts.row_report(rows, root)
    assert "  i8: missing" in text
    assert "  i64: polars-a (source)" in text
    assert rows[("int.arith", "overflow", "i32")] == [("polars-a", "docs")]
    assert text.endswith(f"2/{len(rows)} rows settled")


def test_rows_follow_the_groups_of_functions_lean():
    groups = facts.groups()
    assert groups["int.mod"][:2] == ["overflow", "on_division_by_zero"]
    rows = facts.rows()
    assert len(rows) == len(set(rows))
    assert ("int.arith", "overflow", "i8") in rows
    assert ("fp.arith", "zero_sign", "fp32") in rows
    assert ("agg.order", "list_null_order", "list") in rows
    assert ("agg.order", "list_null_order", "fp64") not in rows
    assert ("rel.sort", "nan_order", "fp32") in rows
    assert ("rel.sort", "list_null_order", "list") in rows


def test_evidence_is_the_strongest_method():
    fact = {"provenance": [{"method": "docs"}, {"method": "replay"}, {"method": "source-reading"}]}
    assert facts.evidence_of(fact) == "engine_test"
    fact["provenance"].append({"method": "manual-repro"})
    assert facts.evidence_of(fact) == "probe"
    assert facts.evidence_of({"provenance": [{"method": "fuzz"}, {"method": "proof"}]}) == "proof"


def test_coverage_of_the_repository():
    """Gate #746: every engine but `UNGATED` settles every row and every
    checklist item."""
    docs = facts.load()
    for engine in facts.gated():  # a loop: a parameter named for an engine selects its backend
        assert facts.gaps(docs, engine) == []
        rows = facts.row_coverage(docs, engine)
        items = facts.coverage(docs, engine)
        n = sum(len(i) for i in items.values())
        assert f"{len(rows)}/{len(rows)} rows settled" in facts.row_report(rows)
        assert f"{n}/{n} items covered; gaps in: none" in facts.report(items)


def test_the_gate_covers_every_engine_but_the_ungated():
    assert set(facts.gated()) == set(facts.engines()) - set(facts.UNGATED)
    assert {"duckdb", "polars", "spark"} <= set(facts.gated())


def test_an_ungated_engine_has_no_lean_profile():
    """An engine leaves `UNGATED` once its profile lands (F370 C4)."""
    for engine in facts.UNGATED:  # a loop: a parameter named for an engine selects its backend
        assert not list((facts.ROOT / engine / "Sverify").glob("*/Profile.lean")), engine


def test_a_fact_needs_a_verdict():
    """The docs pages' summary tables read every fact's verdict."""
    path, fact = next(iter(facts.load().items()))
    del fact["verdict"]
    assert any("verdict" in p for p in facts.validate({path: fact}))


def test_strict_lists_the_gaps():
    docs = {p: f for p, f in facts.load().items() if f.get("engine") != "polars"}
    found = facts.gaps(docs, "polars")
    assert found and all(line.startswith("polars: ") for line in found)
