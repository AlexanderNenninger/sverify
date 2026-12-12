"""The realizability table (#444, step 3b): `obligations reference E` for each
engine, as `substrait-check --realizability` prints it and
`docs/realizability.md` renders it (`sverify_dev.realizability`)."""

import json

import pytest

from _repo import needs_repo
from _sql_lift import TABLES
from sverify.engine import connect, run_plan, written_plan
from sverify_dev import realizability
from sverify_duckdb.sql import lift_duckdb as lift
from sverify_polars.shims import SHIMS


def _facts():
    """`sverify_dev.facts`, which needs jsonschema: the repository's tests
    import it where they use it (the wheel's tests skip those)."""
    from sverify_dev import facts

    return facts


ROOT = realizability.ROOT


@pytest.fixture(scope="module")
def table() -> dict:
    return realizability.table()


@needs_repo
def test_doc_renders(table):
    """The table renders on this branch. Whether `docs/realizability.md` is
    current is not checked here: the `Generated files` workflow rewrites it on
    `main`, so feature branches leave it alone and two PRs never conflict
    over it."""
    assert realizability.render(table).startswith("# Realizability")


def test_engines_and_their_translations(table):
    assert set(table) == {"duckdb", "polars", "spark"}
    assert table["duckdb"]["theorem"] == "Engine.duckdb_sound"
    assert table["polars"]["theorem"] == "Engine.polars_sound"
    assert table["spark"]["theorem"] == "Engine.spark_sound"
    assert table["duckdb"]["side"] == "Engine.NoRaiseSide"
    assert table["polars"]["side"] == "Engine.PolarsSide"
    assert table["spark"]["side"] == "Engine.SparkSide"
    for e in table.values():
        assert e["version"]
        assert not [r for r in e["rows"] if r["case"] == "inconsistent"]


def _ids_exist(engine: str, ids: list[str]) -> list[str]:
    """The ids that name neither a fact nor a test of this repository."""
    missing = []
    for i in ids:
        if "::" in i:
            path, name = i.split("::", 1)
            src = ROOT / "python" / path
            if not src.exists() or f"def {name}(" not in src.read_text():
                missing.append(i)
        elif not any(
            (_facts().facts_dir(e) / f"{i}.json").exists()
            for e in (engine, "duckdb", "polars", "spark")
        ):
            missing.append(i)
    return missing


@needs_repo
def test_every_shim_has_a_note_on_its_engine_page(table):
    """`shims_block` says in words what each shim does: a new shim needs its line in
    `SHIM_NOTES`, and the engine page's block is what it renders."""
    for engine, e in table.items():
        assert not [s["name"] for s in e["shims"] if s["name"] not in realizability.SHIM_NOTES]
        block = realizability.shims_block(engine, e)
        assert block.count("\n| `") == len(e["shims"])


@needs_repo
def test_every_shim_is_proved_or_tested(table):
    """Each shim the table names rests on a Lean theorem (whose existence the
    Lean build checks, `SubstraitLean/Obligations.lean`) or on facts and tests
    that exist here; and each has a cost class."""
    for engine, e in table.items():
        named = {s["name"]: s["cost"] for s in e["shims"]}
        for r in e["rows"]:
            if r["case"] != "shim":
                continue
            assert named[r["shim"]] in ("argument", "expression", "sort"), (engine, r)
            if r["evidence"] == "proved":
                assert r["theorem"], (engine, r)
            else:
                assert r["evidence"] == "tested" and r["facts"], (engine, r)
            assert not _ids_exist(engine, r["facts"]), (engine, r)


@needs_repo
def test_every_unproved_row_names_a_fact(table):
    """A row whose evidence is not a Lean theorem names the facts it rests on
    (#900): the per-plan certificate (`Engine.Refines`) lists exactly these
    rows, so each must say what it rests on."""
    for engine, e in table.items():
        for r in e["rows"]:
            # An uncharacterized option has no row to rest on: no plan reading
            # it is certified (`Engine.Refines`).
            if r["case"] != "uncharacterized" and r["evidence"] != "proved":
                assert r["facts"], (engine, r["option"])


@needs_repo
def test_every_tested_row_names_its_issue_and_version(table):
    """A row that rests on no theorem names the issue tracking its proof
    (#1131, `EngineProfile.tracked`) and the engine version its facts were
    checked at, which is the profile's (#1166). Each cited fact is at a version
    the profile was probed at: its `version` or an `alsoProbed` one, where a fact
    records a later release's behaviour (duckdb-round-digits-3, #2825)."""
    from sverify_dev import canary

    for engine, e in table.items():
        probed = canary.probed(engine)
        for r in e["rows"]:
            if r["case"] == "uncharacterized" or r["evidence"] is None:
                continue
            if r["evidence"] != "proved":
                assert isinstance(r["issue"], int), (engine, r["option"])
                assert r["version"] == e["version"], (engine, r["option"])
            for i in r["facts"]:
                if "::" in i:
                    continue
                fact = _facts().facts_dir(engine) / f"{i}.json"
                if fact.exists():
                    v = json.loads(fact.read_text())["engine_version"]
                    assert v.removeprefix("py-") in probed, (engine, i, v)


@needs_repo
def test_every_tracking_issue_is_open():
    """Every issue a row names as tracking its proof, the reruns' included, is open as
    `engines/tracking-issues.json` records it (#3607). The test reads the record, not
    GitHub: the `Generated files` workflow refreshes it on main after every merge
    (`python -m sverify_dev.facts --tracking`), so a row whose issue closed fails here
    from the next merge on."""
    states = json.loads(_facts().TRACKING.read_text("utf-8"))
    closed = {n for n in _facts().cited_issues() if states.get(str(n), {}).get("state") != "open"}
    assert not closed, closed


@needs_repo
def test_every_row_names_real_facts(table):
    for engine, e in table.items():
        for r in e["rows"]:
            assert not _ids_exist(engine, r["facts"]), (engine, r["option"], r["facts"])
        for f in e["refused_functions"]:
            assert not _ids_exist(engine, f["facts"]), (engine, f)


def test_shim_counts(table):
    """D9's measure: the shims per engine. A new one is a deliberate edit:
    Spark's `decimal_cast`, the writer's double to decimal (ruling 278);
    Polars's and Spark's `quantile_guard`, the continuous quantile (#2540);
    `collect_nulls_empty`, an `array_agg` without NULLs and NULL for no values (rulings 316,
    330), on every engine. D75 dropped
    DuckDB's and Polars's `round: 0.0 for a negative value that rounds to zero`, and
    ruling 301 Polars's `one_zero`. Ruling 329 named DuckDB's `int_avg`, the integer
    `AVG` as `SUM // COUNT`. D78 named each engine's `first` and `last` without
    NULLs, the checker's `agg_nulls`. Polars 2.2 dropped Polars's `nan_through`, its variance of one
    non-finite value (ruling 332). Spark's `writer_sort`, the sort in its ordered `first`,
    `last` and `array_agg` (#2824). Polars's `corr_degenerate_null`, the NULL and NaN cases
    of `COVAR_*` and `CORR` (ruling 374)."""
    assert {k: len(e["shims"]) for k, e in table.items()} == {
        "duckdb": 12,
        "polars": 16,
        "spark": 10,
    }


def test_polars_shims_match_the_python_table(table):
    """Each shim of `_polars_shims.SHIMS` is proved as `Polars.<name>`, or as
    `Shim.<name>` where another engine shares it (`Shims.lean`), by some row,
    and each Polars shim the table proves by `Polars.<name>` is a row of
    `SHIMS` with the same cost."""
    rows = table["polars"]["rows"]
    theorems = {r.get("theorem") for r in rows}
    by_name = {s.name: s for s in SHIMS}
    for s in SHIMS:
        assert {f"Polars.{s.name}", f"Shim.{s.name}"} & theorems, s.name
    costs = {s["name"]: s["cost"] for s in table["polars"]["shims"]}
    for r in rows:
        if r["case"] == "shim" and r.get("theorem") == f"Polars.{r['shim']}":
            assert r["shim"] in by_name, r
            assert by_name[r["shim"]].cost == costs[r["shim"]], r


def test_duckdb_error_side_needs_no_shim(table):
    """The reference raises at its error-side options, so DuckDB's IEEE values
    there are preconditions, not shims."""
    rows = {(r["group"], r["option"]): r for r in table["duckdb"]["rows"]}
    error_side = [
        (None, "nan_creation"),
        (None, "on_domain_error"),
        ("fp.div", "on_division_by_zero"),
    ]
    for key in error_side:
        assert rows[key]["case"] == "precondition", key
        assert rows[key]["tool"] == "raise"


SCHEMAS = {"orders": __import__("ibis").Schema.from_pyarrow(TABLES["orders"].schema)}


def test_clustered_is_a_sort():
    """DuckDB's row of `clustered`: a clustered key runs as `ORDER BY` the
    keys, which puts equal keys next to each other."""
    plan = lift("SELECT id, price FROM orders ORDER BY price", SCHEMAS).plan
    text = json.dumps(plan).replace("SORT_DIRECTION_ASC_NULLS_LAST", "SORT_DIRECTION_CLUSTERED")
    assert "SORT_DIRECTION_CLUSTERED" in text
    orders = TABLES["orders"]
    con = connect("duckdb")
    con.create("orders", orders.schema, [tuple(r.values()) for r in orders.to_pylist()])
    prices = run_plan(con, written_plan(text), "duckdb").column("price").to_pylist()
    assert sorted(prices, key=lambda p: (p is None, p)) == sorted(
        orders.column("price").to_pylist(), key=lambda p: (p is None, p)
    )
    seen: list = []
    for p in prices:
        if seen and seen[-1] != p:
            assert p not in seen, prices
        seen.append(p)


@needs_repo
def test_evidence_levels(table):
    """Each row has a level; a row the Polars lemmas cover is `proof`, a row
    with no fact `missing`, and a fact's level is its strongest check."""
    for engine, e in table.items():
        for r in e["rows"]:
            assert realizability.row_level(engine, r) in realizability.LEVELS
    rows = {(r["group"], r["option"]): r for r in table["polars"]["rows"]}
    assert realizability.row_level("polars", rows[("int.div", "division_type")]) == "proof"
    assert realizability.row_level("duckdb", {"facts": []}) == "missing"
    assert (
        realizability.row_level(
            "duckdb", {"evidence": "proved", "theorem": "Choice.le_sound", "facts": []}
        )
        == "missing"
    )
    # A fact is never `missing`, and only a Lean lemma is `proof`.
    assert realizability.fact_level("duckdb", "duckdb-R1") not in ("missing", "proof")


def test_the_variance_guard_follows_the_profile(table):
    """The SQL writer leaves out DD-3's NaN guard only where the engine's
    profile states its `agg.var` `stat_algo` row without the shim: Spark's.
    DuckDB's row names `nan_through`, and Snowflake has no profile here."""
    from sverify.sql.core._base import var_guard_free

    rows = {
        e: next(
            r for r in table[e]["rows"] if (r["group"], r["option"]) == ("agg.var", "stat_algo")
        )
        for e in ("duckdb", "spark")
    }
    assert rows["duckdb"]["shim"] == "nan_through" and rows["spark"].get("shim") is None
    assert "spark-var-pop-one-nan" in rows["spark"]["facts"]
    assert var_guard_free("spark")
    assert not var_guard_free("duckdb") and not var_guard_free("snowflake")
