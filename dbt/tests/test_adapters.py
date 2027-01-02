"""Adapters other than DuckDB, read through the engine plugin whose SQL
front-end reads the adapter's dialect (#2450): a dbt-spark manifest, no JVM."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import ibis
import pytest
import sverify as sv

import sverify_dbt
from sverify_dbt import adapters, mapping
from sverify_dbt.manifest import Test

# The Spark front-end comes with `sverify-spark` (the dev group installs it).
pytest.importorskip("sverify_spark")

V12 = "https://schemas.getdbt.com/dbt/manifest/v12.json"


def _node(kind: str, name: str, **kw: Any) -> dict[str, Any]:
    return {"resource_type": kind, "name": name, "original_file_path": f"{name}.sql", **kw}


def _test(name: str, on: str, kind: str, column: str | None, **kwargs: Any) -> dict[str, Any]:
    ns, _, base = kind.rpartition(".")
    return _node(
        "test",
        name,
        attached_node=on,
        column_name=column,
        depends_on={"nodes": [on], "macros": [f"macro.{ns or 'dbt'}.test_{base}"]},
        test_metadata={"name": base, "namespace": ns or None, "kwargs": kwargs},
        config={},
    )


def _spark_project(root: Path) -> Path:
    """What `dbt compile` writes for a small dbt-spark project: a source with
    tested columns, a staging model with an enforced contract whose tests
    follow from the source's, and a model the Spark lift refuses."""
    src = "source.shop.raw.orders"
    stg = "model.shop.stg_orders"
    shout = "model.shop.shouted"
    nodes = {
        stg: _node(
            "model",
            "stg_orders",
            relation_name="`analytics`.`stg_orders`",
            compiled_code=(
                "select id, amount * 2 as doubled, status\nfrom `raw`.`orders`\nwhere amount > 0"
            ),
            depends_on={"nodes": [src]},
            config={"materialized": "table", "contract": {"enforced": True}},
            columns={
                "id": {"data_type": "bigint", "constraints": [{"type": "not_null"}]},
                "doubled": {"data_type": "double"},
                "status": {"data_type": "string"},
            },
        ),
        shout: _node(
            "model",
            "shouted",
            relation_name="`analytics`.`shouted`",
            compiled_code="select id, upper(status) as status from `analytics`.`stg_orders`",
            depends_on={"nodes": [stg]},
            config={"materialized": "view"},
        ),
        "test.shop.src_not_null_id": _test("src_not_null_id", src, "not_null", "id"),
        "test.shop.src_unique_id": _test("src_unique_id", src, "unique", "id"),
        "test.shop.src_status": _test(
            "src_status", src, "accepted_values", "status", values=["open", "paid"]
        ),
        "test.shop.not_null_id": _test("not_null_id", stg, "not_null", "id"),
        "test.shop.unique_id": _test("unique_id", stg, "unique", "id"),
        "test.shop.positive": _test(
            "positive", stg, "dbt_utils.expression_is_true", None, expression="doubled > 0"
        ),
        "test.shop.status_known": _test(
            "status_known",
            stg,
            "dbt_utils.expression_is_true",
            None,
            expression="`status` in ('open', 'paid')",
        ),
        "test.shop.shouted_id": _test("shouted_id", shout, "not_null", "id"),
    }
    sources = {
        src: _node(
            "source",
            "orders",
            source_name="raw",
            relation_name="`raw`.`orders`",
            columns={
                "id": {"data_type": "bigint"},
                "amount": {"data_type": "double"},
                "status": {"data_type": "string"},
            },
        )
    }
    manifest = {
        "metadata": {"dbt_schema_version": V12, "adapter_type": "spark", "project_name": "shop"},
        "nodes": nodes,
        "sources": sources,
    }
    (root / "target").mkdir(parents=True)
    (root / "target" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root


def test_a_spark_project_is_checked_under_the_spark_profile(tmp_path: Path) -> None:
    result = sverify_dbt.check(_spark_project(tmp_path), counterexamples=0)
    assert result.adapter == "spark"
    res = {m.name: m for m in result.models}
    stg = res["stg_orders"]
    assert stg.refused is None
    status = {t.name: t.status for t in stg.tests}
    # Backticks are Spark's quotes: `status_known` is read as Spark's SQL.
    assert status == {
        "not_null_id": "proved",
        "unique_id": "proved",
        "status_known": "proved",
        "positive": "not_proved",
    }
    assert stg.contract == []
    assert [c.status for c in stg.constraints] == ["proved"]
    assert "UPPER(status)" in (res["shouted"].refused or "")


@pytest.mark.parametrize(
    ("sql", "says"),
    [
        (
            "from `raw`.`orders` |> order by id |> limit 1 |> where id > 1"
            " |> select id, amount * 2 as doubled, status",
            "pipe syntax",
        ),
        (
            "select id, amount * 2 as doubled, status from `raw`.`orders`"
            " where status in ('new' 'paid')",
            "side by side",
        ),
    ],
)
def test_what_sqlglots_tree_no_longer_shows_is_refused(tmp_path: Path, sql: str, says: str) -> None:
    """#5276, #6937: SQLGlot's tree filters before the limit, and joins the two strings.
    The model reaches the lift as written, which refuses both."""
    root = _spark_project(tmp_path)
    path = root / "target" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["nodes"]["model.shop.stg_orders"]["compiled_code"] = sql
    path.write_text(json.dumps(manifest), encoding="utf-8")
    res = {m.name: m for m in sverify_dbt.check(root, counterexamples=0).models}
    stg = res["stg_orders"]
    assert says in (stg.refused or "")
    assert all(t.status != "proved" for t in stg.tests)


def test_a_contract_mismatch_names_spark(tmp_path: Path) -> None:
    root = _spark_project(tmp_path)
    path = root / "target" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["nodes"]["model.shop.stg_orders"]["columns"]["id"]["data_type"] = "int"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    res = sverify_dbt.check(root, counterexamples=0).models
    stg = next(m for m in res if m.name == "stg_orders")
    assert [(i.column, i.problem) for i in stg.contract or []] == [
        ("id", "declared int, but Spark gives BIGINT")
    ]


TABLES = [("raw", "orders"), ("analytics", "held"), ("analytics", "last")]
CONSTRAINTS: dict[str, tuple[dict[str, Any], list[dict[str, Any]]]] = {
    "column not_null": ({"constraints": [{"type": "not_null"}]}, []),
    "column primary_key": ({"constraints": [{"type": "primary_key"}]}, []),
    "model not_null": ({}, [{"type": "not_null", "columns": ["id"]}]),
    "model primary_key": ({}, [{"type": "primary_key", "columns": ["id"]}]),
}


@pytest.mark.parametrize("adapter", ["spark", "duckdb"])
@pytest.mark.parametrize("stated", CONSTRAINTS)
@pytest.mark.parametrize("tested", [False, True], ids=["id may be NULL", "id is tested"])
def test_a_contract_is_trusted_only_where_dbt_stops_on_a_null(
    tmp_path: Path, adapter: str, stated: str, tested: bool
) -> None:
    """dbt builds the table with a NULL, or several, under each of these on Spark (dbt-spark
    1.11.1, a Parquet table), and on DuckDB under the model's `not_null`. dbt's `unique` passes
    them by. Two fail a reader's `unique_combination_of_columns`, which is proved there only
    where the SELECT is proved to give no NULL (#6490)."""
    if adapter == "duckdb":
        pytest.importorskip("sverify_duckdb")
    q = "`" if adapter == "spark" else '"'
    orders, built, read = (f"{q}{s}{q}.{q}{t}{q}" for s, t in TABLES)
    src, held, last = "source.shop.raw.orders", "model.shop.held", "model.shop.last"
    column, constraints = CONSTRAINTS[stated]
    nodes = {
        held: _node(
            "model",
            "held",
            relation_name=built,
            compiled_code=f"select id from {orders}",
            depends_on={"nodes": [src]},
            config={"materialized": "table", "contract": {"enforced": True}},
            columns={"id": {"data_type": "bigint", **column}},
            constraints=constraints,
        ),
        last: _node(
            "model",
            "last",
            relation_name=read,
            compiled_code=f"select id from {built}",
            depends_on={"nodes": [held]},
            config={"materialized": "view"},
        ),
        "test.shop.held_id": _test("held_id", held, "unique", "id"),
        "test.shop.last_key": _test(
            "last_key",
            last,
            "dbt_utils.unique_combination_of_columns",
            None,
            combination_of_columns=["id"],
        ),
    }
    if tested:
        nodes["test.shop.src_id"] = _test("src_id", src, "not_null", "id")
        nodes["test.shop.src_key"] = _test("src_key", src, "unique", "id")
    source = _node(
        "source",
        "orders",
        source_name="raw",
        relation_name=orders,
        columns={"id": {"data_type": "bigint"}},
    )
    manifest = {
        "metadata": {"dbt_schema_version": V12, "adapter_type": adapter, "project_name": "shop"},
        "nodes": nodes,
        "sources": {src: source},
    }
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    proved = tested or (adapter == "duckdb" and stated != "model not_null")
    result = sverify_dbt.check(tmp_path, counterexamples=0)
    [reader] = [m for m in result.models if m.name == "last"]
    assert [t.status for t in reader.tests] == ["proved" if proved else "not_proved"]
    assert [t.name for t in result.skippable if t.name == "last_key"] == ["last_key"] * proved


def test_a_test_spark_does_not_prove_is_not_proved(tmp_path: Path) -> None:
    """A test is proved only from the verdict on its adapter's engine (F375).
    The portable route proves both tests of a sum over doubles in [0, 1];
    Spark's own profile leaves the order of the sum, NaNs and overflow open,
    so neither is proved, nor skippable (#3696). The tests of the key, which
    none of that reaches, are (#6507)."""
    src, m = "source.shop.raw.pay", "model.shop.totals"
    nodes = {
        m: _node(
            "model",
            "totals",
            relation_name="`analytics`.`totals`",
            compiled_code="select g, sum(amount) as total from `raw`.`pay` group by g",
            depends_on={"nodes": [src]},
            config={"materialized": "table"},
        ),
        "test.shop.amount_nn": _test("amount_nn", src, "not_null", "amount"),
        "test.shop.amount_range": _test(
            "amount_range", src, "dbt_utils.accepted_range", "amount", min_value=0, max_value=1
        ),
        "test.shop.g_nn": _test("g_nn", src, "not_null", "g"),
        "test.shop.key_nn": _test("key_nn", m, "not_null", "g"),
        "test.shop.key_unique": _test("key_unique", m, "unique", "g"),
        "test.shop.total_nn": _test("total_nn", m, "not_null", "total"),
        "test.shop.total_range": _test(
            "total_range", m, "dbt_utils.accepted_range", "total", min_value=0
        ),
        "test.shop.total_small": _test(
            "total_small", m, "dbt_utils.accepted_range", "total", max_value=0
        ),
    }
    sources = {
        src: _node(
            "source",
            "pay",
            source_name="raw",
            relation_name="`raw`.`pay`",
            columns={"g": {"data_type": "bigint"}, "amount": {"data_type": "double"}},
        )
    }
    manifest = {
        "metadata": {"dbt_schema_version": V12, "adapter_type": "spark", "project_name": "shop"},
        "nodes": nodes,
        "sources": sources,
    }
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    # A counterexample is found with the portable value, and Spark's may be another.
    result = sverify_dbt.check(tmp_path, counterexamples=200)
    [totals] = result.models
    assert all(t.counterexample is None for t in totals.tests)
    assert {t.name: (t.status, t.reason) for t in totals.tests} == {
        "key_nn": ("proved", None),
        "key_unique": ("proved", None),
        "total_nn": ("not_proved", "profile_open"),
        "total_range": ("not_proved", "profile_open"),
        "total_small": ("not_proved", "profile_open"),
    }
    open_ = [t for t in totals.tests if t.status == "not_proved"]
    assert all("Spark's own profile leaves options open" in (t.why or "") for t in open_)
    assert {t.name for t in result.skippable} == {"key_nn", "key_unique"}
    [note] = [n for n in totals.notes if "No proved test depends" in n]
    assert "sum_order" in note


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        (
            "select g, sum(amount) as total, sum(cents) as c from `raw`.`pay` group by g",
            {"g_nn": "skippable", "g_unique": "skippable", "c_nn": "runs", "total_nn": "open"},
        ),
        (
            "select g, total, 1 as c from"
            " (select g, sum(amount) as total from `raw`.`pay` group by g) where total > 1",
            {"g_nn": "open", "g_unique": "open", "c_nn": "open", "total_nn": "open"},
        ),
        (
            "select s as g, count(*) as c, max(s) as total from"
            " (select g, sum(amount) as s from `raw`.`pay` group by g) group by s",
            {"g_nn": "open", "g_unique": "open", "c_nn": "open", "total_nn": "open"},
        ),
        (
            "select a.g, 1 as c, 1 as total from"
            " (select g, sum(amount) as s from `raw`.`pay` group by g) a join"
            " (select g, sum(amount) as s from `raw`.`pay` group by g) b"
            " on a.g = b.g and a.s = b.s",
            {"g_nn": "open", "g_unique": "open", "c_nn": "open", "total_nn": "open"},
        ),
    ],
    ids=["output", "filter", "group key", "join key"],
)
def test_each_test_has_the_checkers_verdict_under_sparks_profile(
    tmp_path: Path, sql: str, expected: dict[str, str]
) -> None:
    """#6507: an option that Spark's profile leaves open keeps a test unproved only where it
    reaches a column the test reads, or the rows. A proof that assumes that a `SUM` fits its
    type runs, as before (F631). The tests' verdicts are the checker's own, row for row."""
    src, m = "source.shop.raw.pay", "model.shop.totals"
    columns = {"g": "bigint", "amount": "double", "cents": "bigint"}
    of_model = [("g", "not_null"), ("g", "unique"), ("c", "not_null"), ("total", "not_null")]
    names = ["g_nn", "g_unique", "c_nn", "total_nn"]
    nodes = {
        m: _node(
            "model",
            "totals",
            relation_name="`analytics`.`totals`",
            compiled_code=sql,
            depends_on={"nodes": [src]},
            config={"materialized": "table"},
        ),
        **{f"test.shop.src_{c}": _test(f"src_{c}", src, "not_null", c) for c in columns},
        **{
            f"test.shop.{n}": _test(n, m, kind, c)
            for n, (c, kind) in zip(names, of_model, strict=True)
        },
    }
    sources = {
        src: _node(
            "source",
            "pay",
            source_name="raw",
            relation_name="`raw`.`pay`",
            columns={c: {"data_type": t} for c, t in columns.items()},
        )
    }
    manifest = {
        "metadata": {"dbt_schema_version": V12, "adapter_type": "spark", "project_name": "shop"},
        "nodes": nodes,
        "sources": sources,
    }
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    [totals] = sverify_dbt.check(tmp_path, counterexamples=0).models
    assert totals.refused is None

    def outcome(t: sverify_dbt.TestResult) -> str:
        if t.status == "proved":
            return "skippable" if t.skippable else "runs"
        return "open" if t.reason == "profile_open" else str(t.why)

    assert {t.name: outcome(t) for t in totals.tests} == expected
    assert any("No proved test depends" in n for n in totals.notes) == (
        "skippable" in expected.values()
    )

    report = sv.verify(
        sql.replace("`raw`.`pay`", "pay"),
        tables={"pay": columns},
        requires={"pay": [f"{c} is not null" for c in columns]},
        ensures=[sv.unique(c) if k == "unique" else f"{c} is not null" for c, k in of_model],
        dialect="spark",
        semantics="spark",
        counterexamples=0,
    )
    assert report.meaning is not None
    rows = [c.portable and c.meaning is not None and c.meaning.proved for c in report.ensures]
    assert dict(zip(names, rows, strict=True)) == {
        t.name: t.status == "proved" for t in totals.tests
    }


@pytest.mark.parametrize(
    ("tail", "status"),
    [
        (
            "sum(amount) as total from `raw`.`pay` group by g having sum(amount) > avg(amount)",
            "not_proved",
        ),
        ("count(*) as n from `raw`.`pay` group by g", "proved"),
    ],
)
def test_a_threshold_on_a_double_sum_is_not_proved_on_spark(
    tmp_path: Path, tail: str, status: str
) -> None:
    """With the values bounded and the rows capped (a `dbt_expectations`
    row count on the source), sverify's portable route
    proves the test; Spark's own profile leaves the sum's order open, so a
    model with `having sum(amount) > avg(amount)` is `not_proved` and runs under
    `dbt build`. That keeps the margin check, which only `Report.run` makes,
    out of a proof (#5215). The control counts rows."""
    src, m = "source.shop.raw.pay", "model.shop.totals"
    nodes = {
        m: _node(
            "model",
            "totals",
            relation_name="`analytics`.`totals`",
            compiled_code=f"select g, {tail}",
            depends_on={"nodes": [src]},
            config={"materialized": "table"},
        ),
        "test.shop.g_nn": _test("g_nn", src, "not_null", "g"),
        "test.shop.amount_range": _test(
            "amount_range", src, "dbt_utils.accepted_range", "amount", min_value=0, max_value=1
        ),
        "test.shop.rows_max": _test(
            "rows_max",
            src,
            "dbt_expectations.expect_table_row_count_to_be_between",
            None,
            max_value=100,
        ),
        "test.shop.total_g_nn": _test("total_g_nn", m, "not_null", "g"),
    }
    sources = {
        src: _node(
            "source",
            "pay",
            source_name="raw",
            relation_name="`raw`.`pay`",
            columns={"g": {"data_type": "bigint"}, "amount": {"data_type": "double"}},
        )
    }
    manifest = {
        "metadata": {"dbt_schema_version": V12, "adapter_type": "spark", "project_name": "shop"},
        "nodes": nodes,
        "sources": sources,
    }
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    [totals] = sverify_dbt.check(tmp_path, counterexamples=0).models
    [t] = totals.tests
    why = (totals.refused, t.why)
    assert (t.status, t.skippable) == (status, status == "proved"), why
    assert t.reason == (None if status == "proved" else "profile_open"), why


@pytest.mark.parametrize("adapter", ["postgres", "databricks"])
def test_an_adapter_no_profile_reads_is_refused(tmp_path: Path, adapter: str) -> None:
    """Databricks SQL is refused too: its defaults are not those the Spark
    profile reads Spark's SQL under."""
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "manifest.json").write_text(
        json.dumps(
            {
                "metadata": {"dbt_schema_version": V12, "adapter_type": adapter},
                "nodes": {},
                "sources": {},
            }
        )
    )
    with pytest.raises(sverify_dbt.ProjectError, match=f"the {adapter} adapter.*duckdb.*, spark"):
        sverify_dbt.check(tmp_path)


def _expression(expr: str) -> mapping.Mapped:
    t = Test(
        unique_id="test.p.t",
        name="t",
        kind="dbt_utils.expression_is_true",
        kwargs={"expression": expr},
        on="model.p.m",
        column=None,
        depends_on=[],
        dialect="spark",
    )
    return mapping.test_conditions(t, side="ensures", table_of=lambda _: None)


def test_a_spark_expression_is_read_as_spark_sql() -> None:
    assert _expression("`a b` >= 1 and c is not null").conditions == [
        'coalesce(("a b" >= 1 AND NOT c IS NULL), TRUE)'
    ]


def test_a_spark_expression_outside_the_shared_subset_is_not_checked() -> None:
    got = _expression("a / b > 1")
    assert not got.conditions and "a / b" in (got.reason or "")


def test_the_adapters_type_names_are_its_dialects() -> None:
    """Spark's `TIMESTAMP` is an instant and DuckDB's has no zone: the adapter
    reads the name as every other reader of the dialect does (ruling 502,
    #4943), and says which name the dialect lacks."""
    from sverify_dbt import adapters

    spark = adapters.engine("spark")
    assert isinstance(spark, adapters.LiftedEngine)
    assert spark.create("t", {"ts": "TIMESTAMP"}, "no table") is None
    assert spark.tables["t"].schema() == ibis.schema({"ts": "timestamp('UTC')"})
    why = spark.create("u", {"x": "float64"}, "no table")
    assert why == "no table: column 'x' has type 'float64', which spark does not name"
    assert spark.type_name("int") == "INT" and spark.type_name("float64") == "FLOAT64"
    assert spark.type_name("timestamp") == "TIMESTAMP_LTZ"
    assert spark.type_name("timestamp_ntz") == "TIMESTAMP_NTZ"
    assert spark.type_name("decimal") == "DECIMAL(10, 0)"


def test_a_models_table_keeps_the_lifts_types() -> None:
    """A model's readers take its lifted column types: the name of a timestamp
    without a zone read back as an instant (ruling 502, amendment B)."""
    from sverify_dbt import adapters

    spark = adapters.engine("spark")
    assert isinstance(spark, adapters.LiftedEngine)
    spark.lifted["q"] = ibis.table({"b": "!timestamp", "a": "timestamp('UTC')"}, name="q")
    names = {"a": "TIMESTAMP_LTZ", "b": "TIMESTAMP_NTZ"}
    assert spark.create("m", spark.built("q", names), "no table") is None
    want = ibis.schema({"a": "timestamp('UTC')", "b": "timestamp"})
    assert spark.tables["m"].schema() == want


def test_a_spark_expression_with_a_unary_plus_is_not_checked() -> None:
    """SQLGlot drops the `+`, which casts the string to a double in Spark (SG-12)."""
    got = _expression("c = + '1'")
    assert not got.conditions and "unary +" in (got.reason or "")
    assert _expression("a + 1 > b").conditions


def test_a_hook_that_changes_a_setting_spark_is_read_under(tmp_path: Path) -> None:
    root = _spark_project(tmp_path)
    path = root / "target" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    config = manifest["nodes"]["model.shop.shouted"]["config"]
    for sql, refused in [
        ("SET spark.sql.ansi.enabled = false", True),
        ("SET spark.sql.ansi.enabled=true", False),
        ("SET spark.sql.shuffle.partitions=8", False),
    ]:
        config["pre-hook"] = [{"sql": sql}]
        path.write_text(json.dumps(manifest), encoding="utf-8")
        stg = next(
            m for m in sverify_dbt.check(root, counterexamples=0).models if m.name == "stg_orders"
        )
        assert ("sets spark.sql.ansi.enabled, and" in (stg.refused or "")) is refused, sql


@pytest.mark.parametrize(
    ("sql", "zone", "others"),
    [
        ("SET TIME ZONE 'Europe/Berlin'", True, False),
        ("set time zone /* ours */ local", True, False),
        ("SET TIME ZONE INTERVAL '1' HOUR", True, False),
        ("SET TIME ZONE 'UTC'", False, False),
        ("SET spark.sql.session.timeZone = Europe/Berlin", True, False),
        ("RESET spark.sql.session.timeZone", True, False),
        ("RESET", True, True),
        ("ANALYZE TABLE t COMPUTE STATISTICS; reset; -- all", True, True),
        ("INSERT INTO log SELECT 'reset'", False, False),
    ],
)
def test_the_settings_a_hook_changes_without_their_names(
    sql: str, zone: bool, others: bool
) -> None:
    changed = adapters.engine("spark").changed_settings(sql)
    assert ("spark.sql.session.timeZone" in changed) is zone
    assert ("spark.sql.ansi.enabled" in changed) is others


@pytest.mark.parametrize("on", ["source.shop.raw.orders", "model.shop.stg_orders"])
def test_an_argument_that_does_not_parse_leaves_the_other_tests(tmp_path: Path, on: str) -> None:
    """`value` in Spark's backticks is read as Spark's: it is no SQL in the conditions'."""
    root = _spark_project(tmp_path)
    path = root / "target" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    kind = "dbt_expectations.expect_column_value_lengths_to_equal"
    manifest["nodes"]["test.shop.long"] = _test("long", on, kind, "status", value="`id`")
    path.write_text(json.dumps(manifest), encoding="utf-8")
    stg = next(
        m for m in sverify_dbt.check(root, counterexamples=0).models if m.name == "stg_orders"
    )
    assert stg.refused is None
    tests = {t.name: t for t in stg.tests}
    assert tests["not_null_id"].status == "proved"
    if on == "model.shop.stg_orders":
        assert tests["long"].status != "proved"


@pytest.mark.parametrize(
    ("adapter", "time"),
    [
        ("duckdb", "`'{{ run_started_at }}'::timestamptz`"),
        ("spark", "`TIMESTAMP '{{ run_started_at }}'`"),
    ],
)
def test_the_clocks_hint_names_forms_the_adapter_reads(adapter: str, time: str) -> None:
    """Spark's front-end refuses `::timestamptz` (rulings 385 and 632)."""
    hint = adapters.engine(adapter).clock_hint
    assert time in hint
    assert "`'{{ run_started_at.date() }}'::date`" in hint and "`{{ var() }}`" in hint


def _two_orders(root: Path, sql: str) -> sverify_dbt.ModelResult:
    """A model over the tables `orders` of two schemas, of which only `old`'s has a test."""
    model, old, cur = "model.shop.m", "source.shop.old.orders", "source.shop.cur.orders"
    names = {"old": "db.old.orders", "cur": "db.cur.orders"}
    manifest = {
        "metadata": {"dbt_schema_version": V12, "adapter_type": "spark", "project_name": "shop"},
        "nodes": {
            model: _node(
                "model",
                "m",
                relation_name="db.main.m",
                compiled_code=sql.format(**names),
                depends_on={"nodes": [old, cur]},
                config={"materialized": "table"},
            ),
            "test.shop.src": _test(
                "src", old, "dbt_utils.accepted_range", "k", min_value=0, max_value=1000
            ),
            "test.shop.v": _test("v", model, "dbt_utils.accepted_range", "v", min_value=0),
        },
        "sources": {
            uid: _node(
                "source",
                "orders",
                source_name=schema,
                relation_name=names[schema],
                columns={"k": {"data_type": "bigint"}},
            )
            for uid, schema in ((old, "old"), (cur, "cur"))
        },
    }
    (root / "target").mkdir(parents=True)
    (root / "target" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return sverify_dbt.check(root, counterexamples=0)["m"]


def test_a_column_written_through_source_is_not_read_from_another_schema(tmp_path: Path) -> None:
    """`{{ source('cur', 'orders') }}.k` was read from `old.orders`, whose test proved the
    model's, and `dbt build` left that out, though it fails at a negative `cur.orders.k`
    (#7036). No engine plans a Spark project's SQL first, as DuckDB does."""
    sql = "select (select max({cur}.k + {old}.k) from {old} where {old}.k > 0) as v from {cur}"
    m = _two_orders(tmp_path, sql)
    [t] = m.tests
    assert (t.status, t.skippable) == ("not_checked", False)
    assert "cannot tell which table" in (m.refused or "")


def test_the_same_columns_with_aliases_are_read(tmp_path: Path) -> None:
    sql = "select (select max(o.k) from {old} as o where o.k > 0) as v from {cur} as c"
    [t] = _two_orders(tmp_path, sql).tests
    assert (t.status, t.skippable) == ("proved", True)
