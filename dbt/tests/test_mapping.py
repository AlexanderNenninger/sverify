"""Tests and constraints as conditions, and the compiled SQL's rewrite."""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import pytest
import sverify as sv

from sverify_dbt import mapping
from sverify_dbt.check import _parse, _rewrite, _Unreadable
from sverify_dbt.manifest import Test
from sverify_dbt.result import CheckResult


def t(kind: str, column: str | None = "c", **kwargs) -> Test:
    return Test("test.p.x", "x", kind, kwargs, "model.p.m", column, ["model.p.m"])


def test_a_source_located_in_its_config_is_read_from_files(tmp_path) -> None:
    """dbt-duckdb takes `external_location` from the source's `meta` and its
    `config`; sverify-dbt saw only `meta` and left the files' types undiscovered (Q52)."""
    import json

    from sverify_dbt.manifest import load

    def source(**extra):
        return {
            "resource_type": "source",
            "name": "t",
            "source_name": "s",
            "relation_name": "'f.csv'",
            "columns": {},
            **extra,
        }

    manifest = {
        "metadata": {
            "dbt_schema_version": "https://schemas.getdbt.com/dbt/manifest/v12.json",
            "adapter_type": "duckdb",
            "project_name": "p",
        },
        "nodes": {},
        "sources": {
            "source.p.s.meta": source(meta={"external_location": "f.csv"}),
            "source.p.s.config": source(config={"external_location": "f.csv"}),
            "source.p.s.none": source(),
        },
    }
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "manifest.json").write_text(json.dumps(manifest))
    rel = load(tmp_path).relations
    assert [rel[f"source.p.s.{k}"].external for k in ("meta", "config", "none")] == [
        True,
        True,
        False,
    ]


def test_the_generated_input_names_are_unique() -> None:
    """A model `dim_v2` beside `dim` version 2, or a model `s__t` beside source `s.t`,
    shared one table name, and the reader of both was refused (Q53)."""
    from sverify_dbt.check import _input_names
    from sverify_dbt.manifest import Relation

    def rel(uid: str, kind: str, name: str, **kw) -> Relation:
        return Relation(
            unique_id=uid, resource_type=kind, name=name, relation_name=None, columns={}, **kw
        )

    rels = [
        rel("model.p.dim_v2", "model", "dim_v2"),
        rel("model.p.dim", "model", "dim", version=2),
        rel("model.p.s__t", "model", "s__t"),
        rel("source.p.s.t", "source", "t", source_name="s"),
        rel("model.p.plain", "model", "plain"),
    ]
    names = _input_names(rels)
    assert len(set(names.values())) == len(rels)
    assert names["model.p.plain"] == "plain"


def test_a_test_that_stores_its_failures_is_known_to_do_so(tmp_path) -> None:
    """Skipped, such a test leaves its failure table as the last run wrote it, so
    `check` marks it not skippable (Q39)."""
    import json

    from sverify_dbt.manifest import load

    def node(name: str, **config):
        return {
            "resource_type": "test",
            "name": name,
            "config": config,
            "test_metadata": {"name": "not_null", "kwargs": {"column_name": "a"}},
            "depends_on": {"nodes": ["model.p.m"], "macros": []},
        }

    manifest = {
        "metadata": {
            "dbt_schema_version": "https://schemas.getdbt.com/dbt/manifest/v12.json",
            "adapter_type": "duckdb",
            "project_name": "p",
        },
        "nodes": {
            "model.p.m": {"resource_type": "model", "name": "m", "columns": {}},
            "test.p.plain": node("plain"),
            "test.p.flag": node("flag", store_failures=True),
            "test.p.as_table": node("as_table", store_failures_as="table"),
        },
        "sources": {},
    }
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "manifest.json").write_text(json.dumps(manifest))
    tests = load(tmp_path).tests
    assert {k.split(".")[-1]: t.store_failures for k, t in tests.items()} == {
        "plain": False,
        "flag": True,
        "as_table": True,
    }


def test_a_ref_with_a_package_or_version_picks_that_relation() -> None:
    """`resolve` took the first relation of the name, whichever package or version
    the `ref` named (Q54); with several and no way to tell them apart it names none."""
    from sverify_dbt.manifest import Relation, resolve

    def model(uid: str, **kw) -> Relation:
        name = uid.split(".")[2]
        return Relation(
            unique_id=uid, resource_type="model", name=name, relation_name=None, columns={}, **kw
        )

    rels = {
        u: model(u, **kw)
        for u, kw in {
            "model.a.dim": {},
            "model.b.dim": {},
            "model.a.fact.v1": {"version": 1},
            "model.a.fact.v2": {"version": 2},
        }.items()
    }
    among = list(rels)
    assert resolve("ref('b', 'dim')", among, rels) == "model.b.dim"
    assert resolve("ref('fact', v=2)", among, rels) == "model.a.fact.v2"
    assert resolve("ref('dim')", among, rels) is None
    assert resolve("ref('dim')", ["model.a.dim"], rels) == "model.a.dim"


def _suggestion_project() -> CheckResult:
    """Two packages' models named `dim`, a versioned `dv2` and one model that reads all of
    them, each needing a test (Q72)."""
    from sverify_dbt.manifest import Relation
    from sverify_dbt.result import ModelResult, NeededTest

    def rel(uid: str, name: str, version: int | None = None, reads: list[str] | None = None):
        kind = uid.split(".")[0]
        return Relation(uid, kind, name, None, {}, version=version, depends_on=reads or [])

    dim_mine, dim_other = "model.mine.dim", "model.other.dim"
    versioned = "model.mine.dv.v2"
    top = "model.mine.top"
    relations = {
        dim_mine: rel(dim_mine, "dim"),
        dim_other: rel(dim_other, "dim"),
        versioned: rel(versioned, "dv", 2),
        top: rel(top, "top", reads=[dim_other, versioned]),
        "model.mine.other_top": rel("model.mine.other_top", "other_top", reads=[dim_mine]),
    }

    def need(on: str) -> NeededTest:
        return NeededTest(on=on, column="id", test="not_null", why=None, condition="")

    models = [
        ModelResult(
            name="top", unique_id=top, path=None, ref="ref('top')",
            needed=[need("ref('dim')"), need("ref('dv', v=2)")],
        ),
        ModelResult(
            name="other_top", unique_id="model.mine.other_top", path=None, ref="ref('other_top')",
            needed=[need("ref('dim')")],
        ),
    ]  # fmt: skip
    return CheckResult(project="mine", root="/p", models=models, _relations=relations)


def test_a_suggestion_goes_to_the_relation_the_model_reads() -> None:
    """`ref('dim')` is `other`'s in `top` and `mine`'s in `other_top` (Q72)."""
    found = {
        (s.why[0].split()[0].rstrip(":"), s.relation.unique_id)
        for s in _suggestion_project().suggestions()
    }
    assert found == {
        ("top", "model.other.dim"),
        ("top", "model.mine.dv.v2"),
        ("other_top", "model.mine.dim"),
    }


def test_a_versioned_or_another_packages_relation_gets_a_comment_not_yaml() -> None:
    import yaml

    text = _suggestion_project().suggestions_yaml()
    assert "# Not written as YAML: ref('dv', v=2) (package mine), column id, not_null" in text
    assert "under version 2" in text
    assert "in the package other" in text
    data = yaml.safe_load(text)
    assert [m["name"] for m in data["models"]] == ["dim"]  # only the project's own, unversioned


def conds(test: Test, side: str = "ensures", **kw) -> list:
    return mapping.test_conditions(test, side=side, table_of=lambda _: None, **kw).conditions


@pytest.mark.parametrize(
    ("test", "expected"),
    [
        (t("not_null"), "c IS NOT NULL"),
        (t("accepted_values", values=["a", "b c"]), "c IS NULL OR (c IN ('a', 'b c'))"),
        (t("accepted_values", values=[1, 2], quote=False), "c IS NULL OR (c IN (1, 2))"),
        (t("dbt_utils.accepted_range", min_value=0), "c IS NULL OR (c >= 0)"),
        (
            t("dbt_utils.accepted_range", min_value=0, max_value=9, inclusive=False),
            "c IS NULL OR (c > 0 AND c < 9)",
        ),
        (
            t("dbt_expectations.expect_column_values_to_be_between", max_value=5, strictly=True),
            "c IS NULL OR (c < 5)",
        ),
        (
            t("dbt_expectations.expect_column_values_to_be_in_set", value_set=["x"]),
            "c IN ('x')",
        ),
        (
            t("dbt_expectations.expect_column_values_to_not_be_in_set", value_set=["x"]),
            "c IS NULL OR (c NOT IN ('x'))",
        ),
        (t("dbt_utils.expression_is_true", None, expression="a > b"), "coalesce((a > b), TRUE)"),
        (t("dbt_utils.expression_is_true", expression="> 0"), "coalesce((c > 0), TRUE)"),
        (
            t(
                "dbt_expectations.expect_column_values_to_be_between",
                min_value=1,
                row_condition="kind = 'a'",
            ),
            "NOT coalesce((kind = 'a'), FALSE) OR (c IS NULL OR (c >= 1))",
        ),
    ],
)
def test_row_conditions(test: Test, expected: str) -> None:
    assert conds(test) == [expected]


def test_row_counts_are_caps() -> None:
    be = "dbt_expectations.expect_table_row_count_to_be_between"
    assert conds(t(be, None, max_value=5)) == [sv.max_rows(5)]
    assert conds(t(be, None, min_value=0, max_value=5)) == [sv.max_rows(5)]
    low = mapping.test_conditions(
        t(be, None, min_value=1, max_value=5), side="ensures", table_of=lambda _: None
    )
    assert low.conditions == [] and low.kind == "row_count_lower_bound"
    # an input's test: the cap holds whatever the lower bound is.
    assert conds(t(be, None, min_value=1, max_value=5), "requires") == [sv.max_rows(5)]
    # `strictly` makes the bounds exclusive: the cap is one lower, and a lower bound
    # of 0 is `count > 0`.
    assert conds(t(be, None, max_value=5, strictly=True)) == [sv.max_rows(4)]
    assert conds(t(be, None, max_value=5, strictly=True), "requires") == [sv.max_rows(4)]
    assert not conds(t(be, None, min_value=0, max_value=5, strictly=True))
    never = mapping.test_conditions(
        t(be, None, max_value=0, strictly=True), side="ensures", table_of=lambda _: None
    )
    assert never.conditions == [] and "always fails" in (never.reason or "")
    eq = "dbt_expectations.expect_table_row_count_to_equal"
    assert conds(t(eq, None, value=0)) == [sv.max_rows(0)]
    grouped = mapping.test_conditions(
        t(eq, None, value=1, group_by=["a"]), side="ensures", table_of=lambda _: None
    )
    assert "per group" in (grouped.reason or "")
    filtered = t(eq, None, value=1, row_condition="a > 0")
    assert not conds(filtered)


@pytest.mark.parametrize(
    ("kind", "kwargs", "cols", "holds"),
    [
        ("expect_table_columns_to_match_set", {"column_list": ["B", "a"]}, ["a", "b"], True),
        ("expect_table_columns_to_match_set", {"column_list": ["a"]}, ["a", "b"], False),
        (
            "expect_table_columns_to_match_ordered_list",
            {"column_list": ["a", "b"]},
            ["b", "a"],
            False,
        ),
        (
            "expect_table_columns_to_match_ordered_list",
            {"column_list": ["a", "b"]},
            ["A", "B"],
            True,
        ),
        ("expect_table_columns_to_contain_set", {"column_list": ["a"]}, ["a", "b"], True),
        ("expect_table_columns_to_not_contain_set", {"column_list": ["a"]}, ["a", "b"], False),
        ("expect_table_column_count_to_equal", {"value": 2}, ["a", "b"], True),
        ("expect_table_column_count_to_be_between", {"min_value": 3}, ["a", "b"], False),
        ("expect_column_to_exist", {"column_index": 2}, ["x", "c"], True),
        ("expect_column_to_exist", {"column_index": 1}, ["x", "c"], False),
        ("expect_column_to_exist", {"column_index": 0}, ["x", "c"], True),
        ("expect_column_to_exist", {"column_index": -3}, ["c", "x"], True),
        ("expect_table_column_count_to_be_between", {"max_value": 0}, ["a"], True),
    ],
)
def test_column_set_tests(kind: str, kwargs: dict, cols: list[str], holds: bool) -> None:
    got = mapping.test_conditions(
        t(f"dbt_expectations.{kind}", "c", **kwargs), side="ensures", table_of=lambda _: None
    )
    assert got.conditions == [] and got.schema is not None
    assert (got.schema(cols) is None) == holds


@pytest.mark.parametrize(
    "kind",
    [
        "dbt_utils.at_least_one",
        "dbt_utils.not_constant",
        "dbt_utils.equal_rowcount",
        "dbt_utils.equality",
    ],
)
def test_table_tests_without_a_condition_name_the_test(kind: str) -> None:
    got = mapping.test_conditions(t(kind, None), side="ensures", table_of=lambda _: None)
    assert got.conditions == [] and kind in (got.reason or "")


@pytest.mark.parametrize(
    ("test", "kind"),
    [
        ("dbt_utils.at_least_one", "row_count_lower_bound"),
        ("dbt_utils.recency", "freshness"),
        ("dbt_utils.fewer_rows_than", "other_dataset"),
        ("dbt_expectations.expect_column_mean_to_be_between", "aggregate_statistic"),
        ("dbt_expectations.expect_row_values_to_have_recent_data", "freshness"),
        ("dbt_utils.equality", None),
    ],
)
def test_a_test_on_the_whole_model_is_refused_with_its_kind(test: str, kind: str | None) -> None:
    """#3197: the reason names the kind from `sv.DATASET_KINDS`, and the
    result carries its code, on which a tool leaves the test to dbt."""
    got = mapping.test_conditions(t(test, "c"), side="ensures", table_of=lambda _: None)
    assert got.conditions == [] and got.kind == kind
    if kind:
        assert sv.DATASET_KINDS[kind].refusal() in (got.reason or "")


@pytest.mark.parametrize(
    ("test", "expected"),
    [
        (
            t("dbt_expectations.expect_column_values_to_match_regex", regex="^a.*"),
            "c IS NULL OR (regexp_matches(c, '^a.*'))",
        ),
        (
            t(
                "dbt_expectations.expect_column_values_to_not_match_regex_list",
                regex_list=["a", "b"],
            ),
            "c IS NULL OR (NOT (regexp_matches(c, 'a') AND regexp_matches(c, 'b')))",
        ),
        (
            t(
                "dbt_expectations.expect_column_values_to_not_match_like_pattern_list",
                like_pattern_list=["a%", "b%"],
                match_on="all",
            ),
            "c IS NULL OR (NOT (c LIKE 'a%' OR c LIKE 'b%'))",
        ),
        (
            t(
                "dbt_expectations.expect_column_value_lengths_to_be_between",
                min_value=2,
                max_value=4,
                strictly=True,
            ),
            "c IS NULL OR (length(c) > 2 AND length(c) < 4)",
        ),
        (
            t(
                "dbt_expectations.expect_column_values_to_match_like_pattern_list",
                like_pattern_list=["a%", "%z"],
                match_on="all",
            ),
            "c IS NULL OR (c LIKE 'a%' AND c LIKE '%z')",
        ),
        (
            t("dbt_expectations.expect_column_values_to_not_match_like_pattern", like_pattern="x_"),
            "c IS NULL OR (NOT (c LIKE 'x_'))",
        ),
        (
            t(
                "dbt_expectations.expect_column_value_lengths_to_be_between",
                min_value=2,
                max_value=4,
            ),
            "c IS NULL OR (length(c) >= 2 AND length(c) <= 4)",
        ),
        (
            t("dbt_expectations.expect_column_value_lengths_to_equal", value=3),
            "c IS NULL OR (length(c) = 3)",
        ),
        (t("dbt_utils.not_accepted_values", values=["a"]), "c IS NULL OR (c NOT IN ('a'))"),
        (t("dbt_utils.not_empty_string"), "c IS NULL OR (trim(c) <> '')"),
        (
            t(
                "dbt_expectations.expect_column_pair_values_A_to_be_greater_than_B",
                None,
                column_A="a",
                column_B="b",
                or_equal=True,
            ),
            "coalesce((a >= b), TRUE)",
        ),
        (
            t(
                "dbt_expectations.expect_column_pair_values_to_be_equal",
                None,
                column_A="a",
                column_B="b",
            ),
            "coalesce((a = b), TRUE)",
        ),
    ],
)
def test_string_and_pair_conditions(test: Test, expected: str) -> None:
    assert conds(test) == [expected]


@pytest.mark.parametrize(
    "test",
    [
        t("dbt_expectations.expect_column_values_to_match_regex", regex="a", flags="i"),
        t(
            "dbt_expectations.expect_column_values_to_match_regex_list",
            regex_list=["a"],
            match_on="x",
        ),
        t("dbt_expectations.expect_column_values_to_match_regex_list", regex_list=[]),
    ],
)
def test_string_refusals(test: Test) -> None:
    got = mapping.test_conditions(test, side="ensures", table_of=lambda _: None)
    assert got.conditions == [] and got.reason


def test_where_config_filters_the_rows() -> None:
    test = t("not_null")
    test.where = "status = 'live'"
    assert conds(test) == ["NOT coalesce((status = 'live'), FALSE) OR (c IS NOT NULL)"]


def test_quoted_columns() -> None:
    assert conds(t("not_null", "Order Id")) == ['"Order Id" IS NOT NULL']


def test_unique_needs_not_null_to_be_assumed() -> None:
    """dbt's unique lets NULLs repeat; sv.unique counts them as one key."""
    test = t("unique")
    assert conds(test) == [sv.unique("c")]
    got = mapping.test_conditions(test, side="requires", table_of=lambda _: None)
    assert got.conditions == [] and "not_null" in (got.reason or "")
    assert conds(test, "requires", not_null={"c"}) == [sv.unique("c")]
    combo = t("dbt_utils.unique_combination_of_columns", None, combination_of_columns=["a", "b"])
    assert conds(combo, "requires") == [sv.unique("a", "b")]


def test_relationships() -> None:
    test = Test(
        "test.p.r",
        "r",
        "relationships",
        {"to": "ref('o')", "field": "id"},
        "model.p.i",
        "oid",
        ["model.p.o", "model.p.i"],
        parent="model.p.o",
    )
    names = {"model.p.o": "o"}
    got = mapping.test_conditions(test, side="requires", table_of=names.get)
    assert got.conditions == [sv.references("oid", to=("o", "id"))]
    assert not mapping.test_conditions(test, side="requires", table_of=lambda _: None).conditions
    assert "foreign keys" in (
        mapping.test_conditions(test, side="ensures", table_of=names.get).reason or ""
    )


def test_unmapped() -> None:
    assert "no mapping" in (
        mapping.test_conditions(
            t("dbt_utils.unknown_test"), side="ensures", table_of=lambda _: None
        ).reason
        or ""
    )
    assert "singular" in (
        mapping.test_conditions(
            Test("test.p.s", "s", None, {}, None, None, []), side="ensures", table_of=lambda _: None
        ).reason
        or ""
    )


def test_constraints() -> None:
    pk = mapping.constraint_conditions({"type": "primary_key"}, "id")
    assert pk.conditions == ["id IS NOT NULL", sv.unique("id")]
    check = mapping.constraint_conditions({"type": "check", "expression": "x > 0"}, None)
    assert check.conditions == ["coalesce((x > 0), TRUE)"]
    model_pk = mapping.constraint_conditions({"type": "primary_key", "columns": ["a", "b"]}, None)
    assert model_pk.conditions == ["a IS NOT NULL", "b IS NOT NULL", sv.unique("a", "b")]
    assert not mapping.constraint_conditions({"type": "foreign_key"}, "id").conditions


@pytest.mark.parametrize(
    ("needed", "expected"),
    [
        (
            ("qty", "<", "9000000000000000000", '"qty" IS NULL OR "qty" < 9000000000000000000'),
            (
                "qty",
                "dbt_utils.accepted_range: {arguments: {max_value: 9000000000000000000, "
                "inclusive: false}}",
            ),
        ),
        (
            ("x", ">=", "-5", '"x" IS NULL OR "x" >= -5'),
            ("x", "dbt_utils.accepted_range: {arguments: {min_value: -5}}"),
        ),
        (("q", "IS NOT NULL", None, '"q" IS NOT NULL'), ("q", "not_null")),
        (
            (None, None, None, "a + b < 3"),
            (None, 'dbt_utils.expression_is_true: {arguments: {expression: "a + b < 3"}}'),
        ),
    ],
)
def test_needed_as_dbt_tests(needed: tuple, expected: tuple) -> None:
    column, op, value, sql = needed
    n = SimpleNamespace(column=column, op=op, value=value, sql=sql)
    assert mapping.needed_test(n) == expected


def test_rewrite_reads_inputs_by_name() -> None:
    sql = (
        'with x as (select * from "db"."main"."orders" where a > 0) '
        'select o.a, orders.b from x join "db"."main"."orders" as o on true '
        'join "db"."main"."orders" on true'
    )
    out = _rewrite(sql, {'"db"."main"."orders"': "raw_orders"}, dialect="duckdb")
    assert '"db"' not in out
    assert out == (
        'with x as (select * from "raw_orders" AS orders where a > 0) '
        'select o.a, orders.b from x join "raw_orders" as o on true '
        'join "raw_orders" AS orders on true'
    )


#: Relations as dbt writes them, and their input names.
SCHEMAS = {
    '"db"."cur"."orders"': "cur__orders",
    '"db"."old"."orders"': "old__orders",
    '"db"."main"."lone"': "lone",
}
CUR, OLD, LONE = SCHEMAS


@pytest.mark.parametrize(
    ("sql", "out"),
    [
        (f"select {LONE}.k from {LONE}", 'select "lone".k from "lone"'),
        ("select main.lone.k from " + LONE, 'select lone.k from "lone"'),
        (f"select {CUR}.k from {CUR}", 'select "orders".k from "cur__orders" AS orders'),
        (
            f"select {CUR}.k from {CUR} union all select {OLD}.k from {OLD}",
            'select "orders".k from "cur__orders" AS orders union all '
            'select "orders".k from "old__orders" AS orders',
        ),
        (
            f"with lone as (select {LONE}.k from {LONE}) select lone.k from lone",
            'with lone__cte as (select "lone".k from "lone") select lone.k from lone__cte AS lone',
        ),
        ("select x.a.k from " + LONE + " x", 'select x.a.k from "lone" x'),
    ],
)
def test_rewrite_reads_a_column_written_with_its_schema(sql: str, out: str) -> None:
    """`{{ ref('lone') }}.k` is the input's column."""
    assert _rewrite(sql, SCHEMAS, dialect="duckdb").replace('"lone__cte"', "lone__cte") == out


@pytest.mark.parametrize(
    "sql",
    [
        f"select {CUR}.k from {CUR} where exists (select 1 from {OLD} where {OLD}.k = {CUR}.k)",
        f"select {CUR}.k from {CUR} join {OLD} on {CUR}.k = {OLD}.k",
        f"with lone as (select 1 as k) select {LONE}.k from lone",
        f"select old.orders.k from {CUR}",
        f"select {LONE}.k from {LONE} as lone",
        # A field of `w`'s struct column `cur`, as dbt-spark's relations have no database.
        "select w.cur.orders.k from cur.orders join main.w on true",
    ],
)
def test_rewrite_refuses_a_schema_it_would_lose(sql: str) -> None:
    """Both relations are `orders` in the rewritten query, so `old.orders.k = cur.orders.k`
    compared a column with itself (#7036)."""
    with pytest.raises(_Unreadable, match="cannot tell which table"):
        _rewrite(sql, SCHEMAS | {"cur.orders": "orders", "main.w": "w"}, dialect="duckdb")


def test_rewrite_refuses_sql_that_does_not_tokenize() -> None:
    """An unterminated string is a TokenError, not a ParseError: still a refusal."""
    with pytest.raises(_Unreadable, match="does not parse"):
        _parse("select 'unterminated from t", "duckdb")


def test_rewrite_refuses_unknown_tables() -> None:
    with pytest.raises(_Unreadable, match="no ref or source"):
        _rewrite(
            'select * from "db"."main"."other"',
            {'"db"."main"."orders"': "orders"},
            dialect="duckdb",
        )


@pytest.mark.parametrize(
    "source",
    ["read_csv('/no/such/file.csv')", "read_parquet('s3://bucket/x.parquet') p", "glob('*')"],
)
def test_rewrite_refuses_a_table_function_before_duckdb_binds_it(source: str) -> None:
    """A table function opens a file or URL when DuckDB plans it (#891 2.3):
    the refusal names it, and no DuckDB call has happened by then."""
    with pytest.raises(_Unreadable, match="a table function"):
        _rewrite(
            f"select * from {source}",
            {'"db"."main"."orders"': "orders"},
            dialect="duckdb",
        )


@pytest.mark.parametrize(
    ("sql", "what"),
    [
        ("select id from orders unpivot (v for k in (a, b))", "PIVOT or UNPIVOT"),
        ("select * from orders as o pivot (sum(a) for k in ('x', 'y'))", "PIVOT or UNPIVOT"),
        ("select * from orders at (timestamp => '2020-01-01')", "a historical read"),
        ("select * from orders tablesample (10 percent)", "TABLESAMPLE"),
    ],
)
def test_rewrite_refuses_a_table_with_a_modifier_it_would_drop(sql: str, what: str) -> None:
    """A table the rewrite rebuilds from its name and alias lost its `UNPIVOT`, historical
    read or sample before the lift saw it: `unpivot` turned one row into several and a
    uniqueness proof held on the one (#4520)."""
    with pytest.raises(_Unreadable, match=what):
        _rewrite(sql, {'"db"."main"."orders"': "orders"}, dialect="duckdb")


def test_contract_order_follows_the_declared_columns() -> None:
    from sverify_dbt.check import _contract_order
    from sverify_dbt.manifest import Relation

    def rel(columns: list[str], contract: bool) -> Relation:
        return Relation(
            "model.p.m",
            "model",
            "m",
            None,
            dict.fromkeys(columns),  # type: ignore[arg-type]
            contract=contract,
            materialized="table",
        )

    types = {"a": "INTEGER", "b": "INTEGER"}
    assert list(_contract_order(types, rel(["b", "a"], True))) == ["b", "a"]
    assert list(_contract_order(types, rel(["b", "a"], False))) == ["a", "b"]  # no contract
    assert list(_contract_order(types, rel(["b", "c"], True))) == ["a", "b"]  # a mismatch
    # dbt-duckdb matches the contract's names case-insensitively: `B, A` is `b, a`.
    assert list(_contract_order(types, rel(["B", "A"], True))) == ["b", "a"]


def test_only_types_that_do_not_compare_make_a_type_error_a_rejection() -> None:
    """`check_types`' `ConditionTypeError` is a refusal, by its type, not its words
    (#4945); any other TypeError is a bug that a refusal would hide."""
    import ibis
    import pytest
    import sverify as sv
    from sverify.errors import ConditionTypeError

    from sverify_dbt.check import _REJECTED

    fk = sv.references("a", to=("u", "b"))
    schemas = {"t": ibis.schema({"a": "int64"}), "u": ibis.schema({"b": "date"})}
    with pytest.raises(ConditionTypeError, match="do not compare") as e:
        fk.check_types("t", schemas)
    assert isinstance(e.value, TypeError) and isinstance(e.value, _REJECTED)
    assert not isinstance(TypeError("unsupported operand type(s)"), _REJECTED)


def test_a_snapshots_yaml_columns_are_not_its_table() -> None:
    """dbt adds `dbt_scd_id`, `dbt_updated_at`, `dbt_valid_from` and `dbt_valid_to` to a
    snapshot: with one column declared, a wildcard read of it was planned with one (#4527).
    Only the catalog knows its columns."""
    from sverify_dbt.manifest import Column, Relation

    def snapshot(catalog: dict[str, str] | None) -> Relation:
        return Relation(
            "snapshot.p.snap",
            "snapshot",
            "snap",
            None,
            {"id": Column("id", "integer", [])},
            catalog=catalog,
        )

    assert snapshot(None).declared_types() is None
    full = {"id": "INTEGER", "dbt_scd_id": "VARCHAR"}
    assert snapshot(full).declared_types() == full


def test_rewrite_reads_a_series_function() -> None:
    sql = "select i from range(3) t(i)"
    assert _rewrite(sql, {}, dialect="duckdb") == sql


def test_rewrite_renames_a_cte_named_like_an_input() -> None:
    """The input's bare name would read the CTE (#3697): the CTE is renamed,
    and what reads it keeps the name it used."""
    sql = (
        'with payments as (select id from "db"."main"."payments" where id is not null) '
        'select a.id, payments.id from "db"."main"."payments" a join payments on true'
    )
    out = _rewrite(sql, {'"db"."main"."payments"': "payments"}, dialect="duckdb")
    assert out == (
        'with "payments__cte" as (select id from "payments" where id is not null) '
        'select a.id, payments.id from "payments" a join "payments__cte" AS payments on true'
    )


def test_rewrite_keeps_an_inputs_column_aliases() -> None:
    """`AS p(other, id)` renames the input's columns by position (#3698)."""
    sql = 'select id from "db"."main"."payments" as p(other, id)'
    out = _rewrite(sql, {'"db"."main"."payments"': "payments"}, dialect="duckdb")
    assert out == 'select id from (SELECT * FROM "payments") as p(other, id)'


@pytest.mark.parametrize(
    ("dialect", "relation", "sql", "want"),
    [
        # Text before and after a name stays as written, whatever its characters.
        (
            "duckdb",
            '"db"."main"."o"',
            "select '\u00e9\U0001f600' as s /* db.main.o */, d + interval '1 day ago' as r\n"
            '  from "db"."main"."o" -- the orders\n  where s <> \'"db"."main"."o"\'',
            "select '\u00e9\U0001f600' as s /* db.main.o */, d + interval '1 day ago' as r\n"
            '  from "orders" AS o -- the orders\n  where s <> \'"db"."main"."o"\'',
        ),
        ("duckdb", '"db"."main"."o"', "from db.main.o select 1", 'from "orders" AS o select 1'),
        ("duckdb", "'data/o.csv'", "select * from 'data/o.csv' t", 'select * from "orders" t'),
        ("spark", "`raw`.`o`", "select + '1' from raw.`o` t", "select + '1' from `orders` t"),
    ],
)
def test_rewrite_keeps_the_text_as_written(
    dialect: str, relation: str, sql: str, want: str
) -> None:
    """#5295: the lift's checks read the text, so only the names change."""
    assert _rewrite(sql, {relation: "orders"}, dialect=dialect) == want


@pytest.mark.parametrize(
    ("test", "why"),
    [
        # dbt keeps a Jinja argument unrendered in the manifest (#3699).
        (t("accepted_values", values="{{ var('statuses') }}"), "argument values"),
        (t("dbt_utils.not_accepted_values", values=["{{ var('x') }}"]), "argument values"),
        (t("dbt_utils.expression_is_true", None, expression="c > {{ var('lo') }}"), "Jinja"),
        # dbt also renders a bare call of var, env_var, ref, source or doc,
        # and comments (#4525).
        (t("accepted_values", values=['var("ok")']), "argument values"),
        (t("accepted_values", values=[" env_var('X') "]), "argument values"),
        (t("dbt_utils.accepted_range", min_value="var('lo')"), "argument min_value"),
        (t("accepted_values", values=["a{# b #}"]), "argument values"),
        # dbt iterates a string character by character.
        (t("accepted_values", values="paid"), "its values are no list"),
        (t("dbt_utils.not_accepted_values", values="paid"), "its values are no list"),
    ],
)
def test_a_list_argument_must_be_a_list_of_values(test: Test, why: str) -> None:
    got = mapping.test_conditions(test, side="ensures", table_of=lambda _: None)
    assert not got.conditions and why in (got.reason or "")


@pytest.mark.parametrize(
    ("kind", "macro", "mapped"),
    [
        ("not_null", "macro.dbt.test_not_null", True),
        ("not_null", None, True),
        ("dbt_utils.accepted_range", "macro.dbt_utils.test_accepted_range", True),
        # A project's own `test_not_null` overrides dbt's (#3700).
        ("not_null", "macro.shop.test_not_null", False),
        ("not_null", "", False),
        # Another package's `not_null`, read so far as dbt's.
        ("quality.not_null", "macro.quality.test_not_null", False),
        ("quality.not_null", None, False),
    ],
)
def test_a_test_is_mapped_only_for_the_macro_its_mapping_reads(
    kind: str, macro: str | None, mapped: bool
) -> None:
    given = t(kind, min_value=0) if kind.endswith("accepted_range") else t(kind)
    test = dataclasses.replace(given, macro=macro)
    got = mapping.test_conditions(test, side="ensures", table_of=lambda _: None)
    assert bool(got.conditions) == mapped
    if not mapped:
        assert "dbt runs" in (got.reason or "")


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, ["coalesce((c > 0), TRUE)"]),
        ({"row_condition": "d = 1"}, ["NOT coalesce((d = 1), FALSE) OR (coalesce((c > 0), TRUE))"]),
        ({"test_condition": "= false"}, []),
        ({"group_by_columns": ["d"]}, []),
    ],
)
def test_a_test_is_read_as_the_macro_dbt_runs(kwargs: dict, expected: list) -> None:
    """With dbt_utils and dbt_expectations installed, dbt may run
    dbt_expectations' `expression_is_true` for `dbt_utils.expression_is_true`:
    its arguments are read as that package's."""
    test = dataclasses.replace(
        t("dbt_utils.expression_is_true", None, expression="c > 0", **kwargs),
        macro="macro.dbt_expectations.test_expression_is_true",
    )
    assert conds(test) == expected


def test_needs_as_dbt_tests() -> None:
    """`Report.needs` gives the column, comparison and bound directly."""
    assert mapping.dbt_test("q", "IS NOT NULL", None, '"q" IS NOT NULL') == "not_null"
    assert mapping.dbt_test("q", ">=", "0", "") == (
        "dbt_utils.accepted_range: {arguments: {min_value: 0}}"
    )
    assert mapping.dbt_test("q", "<>", "0", '"q" IS NULL OR "q" <> 0') == (
        'dbt_utils.expression_is_true: {arguments: {expression: "\\"q\\" IS NULL OR \\"q\\" <> 0"}}'
    )


@pytest.mark.parametrize(
    "cond",
    [
        "c IS NULL OR (regexp_matches(c, '^a'))",
        "c IS NULL OR (c LIKE 'a%' OR c LIKE 'b%')",
        "c IS NULL OR (length(c) >= 2 AND length(c) <= 4)",
        "c IS NULL OR (trim(c) <> '')",
        "c IS NULL OR (NOT (c LIKE 'x'))",
    ],
)
def test_sverify_proves_a_test_it_is_given(cond: str) -> None:
    """The conditions are in the lift's subset: the same test upstream proves them."""
    report = sv.verify(
        "select c from t",
        tables={"t": {"c": "VARCHAR"}},
        semantics="duckdb",
        requires={"t": [cond]},
        ensures=[cond],
        on_inferred="error",
    )
    assert report.ensures[0].proved


def ranges(**kw) -> Test:
    return t("dbt_utils.mutually_exclusive_ranges", None, **kw)


def test_mutually_exclusive_ranges_on_plain_columns() -> None:
    """dbt-utils 1.4.1's macro fails a NULL bound and any row whose upper bound
    passes the next lower bound, so every variant implies sv.non_overlapping."""
    want = sv.non_overlapping("lo", "hi", by=("k",))
    for gaps in ("allowed", "not_allowed", "required"):
        test = ranges(lower_bound_column="lo", upper_bound_column="hi", partition_by="k", gaps=gaps)
        assert conds(test, "requires") == [want]
    both = ranges(lower_bound_column="lo", upper_bound_column="hi", partition_by="a, b")
    assert conds(both, "requires") == [sv.non_overlapping("lo", "hi", by=("a", "b"))]
    alone = ranges(lower_bound_column="lo", upper_bound_column="hi")
    assert conds(alone, "requires") == [sv.non_overlapping("lo", "hi")]


def test_mutually_exclusive_ranges_in_ensures_adds_the_rows_conditions() -> None:
    test = ranges(lower_bound_column="lo", upper_bound_column="hi", partition_by="k")
    assert conds(test) == [sv.non_overlapping("lo", "hi", by=("k",)), "hi IS NOT NULL", "lo < hi"]
    zero = ranges(lower_bound_column="lo", upper_bound_column="hi", zero_length_range_allowed=True)
    assert conds(zero)[2] == "lo <= hi"
    gapless = ranges(lower_bound_column="lo", upper_bound_column="hi", gaps="not_allowed")
    assert conds(gapless) == []


def test_an_open_end_needs_every_start_before_it() -> None:
    """`coalesce(hi, L)` reads a NULL end as L. A row starting at L or later
    could follow the open row, so the test implies the condition only with a
    test that `lo < L`."""
    end = "timestamp '9999-12-31'"
    test = ranges(
        lower_bound_column="lo", upper_bound_column=f"coalesce(hi, {end})", partition_by="k"
    )
    got = mapping.test_conditions(test, side="requires", table_of=lambda _: None)
    assert got.conditions == [] and "lo < CAST('9999-12-31' AS TIMESTAMP)" in (got.reason or "")
    want = [sv.non_overlapping("lo", "hi", by=("k",))]
    for sibling in [
        t("dbt_utils.expression_is_true", None, expression=f"lo < {end}"),
        t("dbt_utils.expression_is_true", "lo", expression=f"< {end}"),
        t("dbt_utils.accepted_range", "lo", max_value=end, inclusive=False),
        t("dbt_utils.expression_is_true", None, expression=f"lo IS NULL OR lo < {end}"),
    ]:
        assert conds(test, "requires", siblings=[sibling]) == want, sibling
    for other in [
        t("dbt_utils.accepted_range", "lo", max_value=end),  # lo <= L
        t("dbt_utils.expression_is_true", None, expression=f"hi < {end}"),
        t("dbt_utils.expression_is_true", None, expression="lo < timestamp '9999-12-30'"),
        # Rows with `flag` NULL may start at L or later (review of #2209).
        t("dbt_utils.expression_is_true", None, expression=f"flag IS NULL OR lo < {end}"),
    ]:
        assert conds(test, "requires", siblings=[other]) == [], other
    assert conds(test) == []  # ensures: no column states the open end


@pytest.mark.parametrize(
    "kw",
    [
        {"lower_bound_column": "lo + 1", "upper_bound_column": "hi"},
        {"lower_bound_column": "lo", "upper_bound_column": "greatest(hi, lo)"},
        {"lower_bound_column": "lo", "upper_bound_column": "hi", "partition_by": "k || 'x'"},
    ],
)
def test_mutually_exclusive_ranges_on_expressions_are_not_mapped(kw: dict) -> None:
    got = mapping.test_conditions(ranges(**kw), side="requires", table_of=lambda _: None)
    assert got.conditions == [] and "dbt still runs it" in (got.reason or "")


def test_mutually_exclusive_ranges_with_where_is_not_mapped() -> None:
    test = ranges(lower_bound_column="lo", upper_bound_column="hi")
    test.where = "k > 0"
    assert conds(test, "requires") == []


@pytest.mark.parametrize("raw", [[None], "test", ["a", None], [""]])
def test_a_column_list_that_names_no_columns_is_not_read(raw) -> None:
    """#2414: dbt-core's `TestInvalidModelCombinationOfColumns` writes
    `combination_of_columns: [null]` and `combination_of_columns: "test"`.
    sverify-dbt names the test and leaves it not checked, with a reason, where
    it crashed joining `None` into the test's label."""
    test = t("dbt_utils.unique_combination_of_columns", None, combination_of_columns=raw)
    assert test.columns == ()
    assert test.short == "dbt_utils.unique_combination_of_columns"
    got = mapping.test_conditions(test, side="ensures", table_of=lambda _: None)
    assert got.conditions == [] and got.reason == "its columns are no list of column names"


def _rel(field) -> Test:
    return Test(
        "test.p.r",
        "r",
        "relationships",
        {"to": "ref('o')", "field": field},
        "model.p.i",
        "oid",
        ["model.p.o", "model.p.i"],
        parent="model.p.o",
    )


@pytest.mark.parametrize("field", [["a", "b"], 3, {"a": 1}])
def test_a_relationships_field_that_is_no_name_has_no_condition(field) -> None:
    """Raised before (#3181), or, for a dict, read its first key."""
    got = mapping.test_conditions(_rel(field), side="requires", table_of={"model.p.o": "o"}.get)
    assert not got.conditions
    assert "field is not one column name" in (got.reason or "")


def test_a_test_sverify_rejects_has_no_condition(monkeypatch) -> None:
    """One test never stops the run (#3181): what sverify rejects is its reason."""

    def rejects(*_a, **_k):
        raise ValueError("unique() needs at least one column")

    monkeypatch.setattr(sv, "unique", rejects)
    got = mapping.test_conditions(t("unique"), side="ensures", table_of=lambda _: None)
    assert not got.conditions
    assert got.reason == (
        "sverify cannot read it: unique() needs at least one column; dbt still runs it"
    )


def test_constraint_columns_are_names() -> None:
    """A string is one column, not its letters; a column that is no name has no condition."""
    one = mapping.constraint_conditions({"type": "unique", "columns": "ab"}, None)
    assert one.conditions == [sv.unique("ab")]
    bad = mapping.constraint_conditions({"type": "unique", "columns": [1]}, None)
    assert not bad.conditions
    assert "not column names" in (bad.reason or "")


def _thresholds(**config) -> Test:
    return Test("test.p.x", "x", "not_null", {}, "model.p.m", "c", ["model.p.m"], **config)


@pytest.mark.parametrize(
    "config",
    [
        {"error_if": "> 10"},
        {"warn_if": ">= 5", "error_if": "> 100"},
        {"severity": "warn", "warn_if": "> 3"},
        {"fail_calc": "count(1)", "error_if": "> 0"},
    ],
)
def test_a_test_with_thresholds_is_proved_by_its_strict_condition(config: dict) -> None:
    """dbt-adapters 1.24.5, `default__get_test_sql`: the test compares
    `fail_calc` over its failing rows with `warn_if` and `error_if`. With no
    failing row, `count(*)` is 0 on any model, an empty one included."""
    assert conds(_thresholds(**config)) == ["c IS NOT NULL"]


@pytest.mark.parametrize("config", [{"error_if": "< 5"}, {"warn_if": "= 0"}])
def test_a_test_that_fails_with_no_failing_row_is_not_proved(config: dict) -> None:
    got = mapping.test_conditions(_thresholds(**config), side="ensures", table_of=lambda _: None)
    assert got.conditions == []
    assert got.reason and got.reason.startswith("the check fails when every row meets it")


@pytest.mark.parametrize(
    "calc",
    [
        "coalesce(sum(n), 0)",
        "count(*) + 1",
        "count(a) + count(b)",
        "sum(n) * 2",
        # NULL over no failing rows, which dbt reports as an error (#4530 Q16).
        "sum(n)",
        # `b` need not be a column of the failing rows (#4530 Q17).
        "count(b)",
    ],
)
def test_a_fail_calc_it_cannot_evaluate_over_no_rows_is_not_proved(calc: str) -> None:
    """`coalesce(sum(n), 0)` is 0 over no failing rows, which `error_if: "< 5"`
    fails: sverify reads only the aggregates whose value there it knows."""
    test = _thresholds(fail_calc=calc, error_if="< 5")
    got = mapping.test_conditions(test, side="ensures", table_of=lambda _: None)
    assert got.conditions == [] and got.reason and "fail_calc" in got.reason


def test_dbts_default_thresholds_are_strict() -> None:
    assert _thresholds().strict and conds(_thresholds()) == ["c IS NOT NULL"]
    # Under severity warn, error_if is never compared.
    assert _thresholds(severity="warn", error_if="< 5").strict


@pytest.mark.parametrize(
    ("test", "expected"),
    [
        # The join of dbt-expectations' set test fails a NULL (#4523).
        (t("dbt_expectations.expect_column_values_to_be_in_set", value_set=["x"]), "c IN ('x')"),
        # A NULL in an unquoted list makes `NOT IN` never TRUE, so
        # accepted_values passes every row (#4524); a join, and the
        # negative tests, drop it.
        (
            t("accepted_values", values=["a", "NULL"], quote=False),
            "coalesce((c IN (a, NULL)), TRUE)",
        ),
        (
            t(
                "dbt_expectations.expect_column_values_to_be_in_set",
                value_set=["a", "NULL"],
                quote_values=False,
            ),
            "c IN (a)",
        ),
        (
            t("dbt_utils.not_accepted_values", values=["a", "NULL"], quote=False),
            "c IS NULL OR (c NOT IN (a))",
        ),
        # A bound that a row can make NULL: dbt keeps the rows where no
        # comparison is FALSE (#4524).
        (
            t("dbt_utils.accepted_range", min_value="floor_amt", max_value="cap"),
            "coalesce((c >= floor_amt), TRUE) AND coalesce((c <= cap), TRUE)",
        ),
        (
            t(
                "dbt_expectations.expect_column_values_to_be_between",
                min_value="floor_amt",
                max_value=9,
            ),
            "coalesce((c >= floor_amt AND c <= 9), TRUE)",
        ),
        (t("dbt_utils.accepted_range", min_value="'a'"), "c IS NULL OR (c >= 'a')"),
    ],
)
def test_a_condition_passes_what_dbts_failure_query_does_not_find(
    test: Test, expected: str
) -> None:
    assert conds(test) == [expected]


def test_the_conditions_agree_with_the_failure_queries_on_nulls() -> None:
    """Each condition is TRUE or NULL exactly where the macro's query finds
    no failing row, over every NULL pattern of the column and its bounds."""
    duckdb = pytest.importorskip("duckdb")
    con = duckdb.connect()
    con.execute(
        "create table r as select * from (values (1, 0, 5), (1, NULL, 5), (1, 0, NULL), "
        "(1, NULL, NULL), (NULL, 0, 5), (9, 0, 5), (9, NULL, 5), (-1, NULL, 5)) v(c, lo, hi)"
    )
    cases = [
        (
            t("dbt_utils.accepted_range", min_value="lo", max_value="hi"),
            "not c >= lo or not c <= hi",
        ),
        (
            t(
                "dbt_expectations.expect_column_values_to_be_between",
                min_value="lo",
                max_value="hi",
            ),
            "not (1=1 and c >= lo and c <= hi)",
        ),
    ]
    for test, failing in cases:
        (cond,) = conds(test)
        rows = lambda q: con.execute(f"select c, lo, hi from r where {q} order by all").fetchall()  # noqa: E731
        assert rows(f"not coalesce({failing}, FALSE)") == rows(f"coalesce(({cond}), FALSE)")


def test_a_quoted_column_is_compared_as_dbt_passes_it() -> None:
    """dbt passes the macro `"c"`, quotes included, and the macro compares it
    with the adapter's raw column names: the test fails where the unquoted
    name would pass (#4529)."""
    test = t("dbt_expectations.expect_column_to_exist", "c", column_name='"c"')
    got = mapping.test_conditions(test, side="ensures", table_of=lambda _: None)
    assert got.schema is not None and got.schema(["c"]) is not None


def test_a_suggested_name_is_a_yaml_scalar_that_reads_back() -> None:
    """Q73: `on`, `1e3`, `a: b` and `#x` are not plain YAML strings; `orders` stays plain."""
    import yaml

    from sverify_dbt.result import _scalar

    for name in ("orders", "on", "yes", "1e3", "a: b", "#x", "- x", "it's", 'say "hi"'):
        assert yaml.safe_load(f"- name: {_scalar(name)}")[0]["name"] == name, name
    assert _scalar("orders") == "orders"


#: Texts that read one way in SQLGlot and, for all one knows, another in the engine.
_UNCLEAR = [
    "a = b in (true)",
    "a = b not in (true, false)",
    "a <> b between false and true",
    "a = b < c",
    "a < b = c",
    "a = b = c",
    "id > 0 or a = b in (true)",
    "coalesce(a = b in (true), false)",
    "a between 1 and b is null",
    "a not between 1 and b is not null",
]


@pytest.mark.parametrize(
    ("dialect", "text"),
    [(d, t) for d in ("snowflake", "spark") for t in _UNCLEAR]
    + [
        ("snowflake", t)
        for t in (
            "a = b is null",
            "a <> b is not null",
            "a < b is null and a = (b is null)",
            "coalesce(a = b is null, true)",
            "a = b is null and (a = b) is null",
        )
    ],
)
def test_comparisons_beside_each_other_need_parentheses(dialect: str, text: str) -> None:
    """Spark reads `a = b IN (x)` as `(a = b) IN (x)`, SQLGlot as `a = (b IN (x))`, and
    Snowflake doesn't say how it reads that or `a = b IS NULL` (#6920)."""
    with pytest.raises(ValueError, match="beside each other without parentheses"):
        mapping._fragment(text, dialect)


def test_comparisons_read_with_parentheses_and_where_nothing_is_unclear() -> None:
    for text, want in {
        "(a = b) is null": "(a = b) IS NULL",
        "a = (b is null)": "a = (b IS NULL)",
        "a is null = b": "(a IS NULL) = b",
        "a > 0 or b is null": "a > 0 OR b IS NULL",
        "(a is null)": "(a IS NULL)",
        "a = (b in (1, 2))": "a = (b IN (1, 2))",
        "(a not between 1 and b) is null": "(NOT a BETWEEN 1 AND b) IS NULL",
        "a between 1 and (b is null)": "a BETWEEN 1 AND (b IS NULL)",
        "a between 1 and 2 or (a) is null": "a BETWEEN 1 AND 2 OR (a) IS NULL",
        "not a = b and a + 1 < b": "NOT a = b AND a + 1 < b",
    }.items():
        assert mapping._fragment(text, "snowflake") == want
    assert mapping._fragment("a = b is null", "spark") == "(a = b) IS NULL"
    assert mapping._fragment("a = b is null", "duckdb") == "a = b is null"


_BOUNDED = [
    ("dbt_utils.accepted_range", "min_value", "c >= {}"),
    ("dbt_utils.accepted_range", "max_value", "c <= {}"),
    ("dbt_expectations.expect_column_values_to_be_between", "max_value", "c <= {}"),
    ("dbt_expectations.expect_column_value_lengths_to_be_between", "min_value", "length(c) >= {}"),
    ("dbt_expectations.expect_column_value_lengths_to_equal", "value", "length(c) = {}"),
]


@pytest.mark.parametrize(("kind", "argument", "want"), _BOUNDED)
def test_a_bound_is_read_with_its_column(kind: str, argument: str, want: str) -> None:
    """dbt writes `c >= m is null`, whose precedence Snowflake doesn't document, though
    `m is null` is clear alone (#6928)."""

    def mapped(bound: str | int) -> mapping.Mapped:
        test = Test("test.p.x", "x", kind, {argument: bound}, "model.p.m", "c", ["model.p.m"])
        test = dataclasses.replace(test, dialect="snowflake")
        return mapping.test_conditions(test, side="ensures", table_of=lambda _: None)

    for bound in (3, "3", "m", "m + 1", "(m is null)"):
        [cond] = mapped(bound).conditions
        assert want.format(str(bound).replace("is null", "IS NULL")) in cond
    refused = mapped("m is null")
    assert not refused.conditions
    assert "beside each other without parentheses" in str(refused)
    assert "sverify_column" not in str(refused)


@pytest.mark.parametrize("dialect", ["snowflake", "spark"])
def test_a_string_is_read_only_by_escapes_that_the_engine_states(dialect: str) -> None:
    """SQLGlot reads `'\1'` as U+0001 for Snowflake and as `1` for Spark, whatever the
    engine does (#6936)."""
    for text, value in {
        r"'it\'s'": "'it''s'",
        r"'a\tb\\n'": "'a\tb\\n'",
        r"'\u00e9'": "'é'",
        r"'\\u00e9'": r"'\u00e9'",
        "'100%'": "'100%'",
    }.items():
        assert mapping._fragment(f"s = {text}", dialect) == f"s = {value}"
    for text in (r"'\1'", r"'a\xe9'", r"'\x4'", r"'\u00e'", r"'\ud83d'", r"'\0'", r"'\d'"):
        with pytest.raises(ValueError, match="doesn't read one of its escapes"):
            mapping._fragment(f"a = 1 and s in ('b', {text})", dialect)


_DBT_WRITES = [
    ("dbt_utils.accepted_range", "min_value", "1 = 2 or not c >= {}"),
    ("dbt_utils.accepted_range", "max_value", "1 = 2 or not c <= {}"),
    (
        "dbt_expectations.expect_column_values_to_be_between",
        "min_value",
        "not ((1=1 and c >= {}) = true)",
    ),
    (
        "dbt_expectations.expect_column_value_lengths_to_be_between",
        "max_value",
        "not ((1=1 and length(s) <= {}) = true)",
    ),
    (
        "dbt_expectations.expect_column_value_lengths_to_equal",
        "value",
        "not ((length(s) = {}) = true)",
    ),
]
_ALONE = ("3", "m", "m + 1", "(m is null)::int", "(0 or m > 5)::int")
_OPERATORS = ("0 or m > 5", "0 and m > 5", "m and not m > 5", "0 or m is null", "0 is not null")


@pytest.mark.parametrize(("kind", "argument", "failing"), _DBT_WRITES)
def test_a_bound_with_an_operator_passes_the_rows_that_dbt_passes(
    kind: str, argument: str, failing: str
) -> None:
    """dbt writes a bound without parentheses, so its `or` ends the `not` of
    `accepted_range`, and its `and` can fail a row with a NULL (#6974)."""
    duckdb = pytest.importorskip("duckdb")
    con = duckdb.connect()
    con.execute(
        "create table r as select c, repeat('x', c) as s, m from "
        "(values (NULL), (0), (1), (3), (9)) a(c), (values (NULL), (0), (1), (3), (9)) b(m)"
    )

    def rows(where: str) -> list:
        return con.execute(f"select c, m from r where {where} order by all").fetchall()

    column = "s" if "lengths" in kind else "c"
    for bound in _ALONE + _OPERATORS:
        mapped = mapping.test_conditions(
            t(kind, column, **{argument: bound}), side="ensures", table_of=lambda _: None
        )
        if "accepted_range" in kind and bound in _OPERATORS:
            assert not mapped.conditions
            assert "put the bound in parentheses" in str(mapped)
            continue
        [cond] = mapped.conditions
        passed = rows(f"not coalesce({failing.format(bound)}, FALSE)")
        assert rows(f"coalesce(({cond}), FALSE)") == passed, bound


@pytest.mark.parametrize("dialect", ["duckdb", "snowflake", "spark"])
def test_a_bound_of_accepted_range_has_no_operator_outside_parentheses(dialect: str) -> None:
    for bound in ("0 or m > 5", "0 and m > 5", "not m"):
        test = dataclasses.replace(t("dbt_utils.accepted_range", min_value=bound), dialect=dialect)
        mapped = mapping.test_conditions(test, side="requires", table_of=lambda _: None)
        assert not mapped.conditions
        assert "put the bound in parentheses" in str(mapped)


@pytest.mark.parametrize(
    "test",
    [
        t("dbt_utils.expression_is_true", expression="= 1) or (m > 5"),
        t("dbt_utils.expression_is_true", None, expression="c = 1) or (m > 5"),
        t("dbt_utils.expression_is_true", None, expression="c = 1", condition="m = 1) or (c > 5"),
        t("dbt_expectations.expect_column_value_lengths_to_equal", value="1) or (m > 5"),
        t("accepted_values", values=["1) or (m in (5)"], quote=False),
        dataclasses.replace(t("not_null"), where="m = 1) or (m > 5"),
    ],
    ids=lambda test: f"{test.kind} {test.where or next(iter(test.kwargs))}",
)
def test_text_that_closes_dbts_own_parenthesis_stays_with_dbt(test: Test) -> None:
    """dbt writes `not(c = 1) or (m > 5)`, and not `not((c = 1) or (m > 5))`."""
    for dialect in ("duckdb", "snowflake"):
        mapped = mapping.test_conditions(
            dataclasses.replace(test, dialect=dialect), side="ensures", table_of=lambda _: None
        )
        assert not mapped.conditions


def test_a_parenthesis_in_a_string_or_a_comment_is_none() -> None:
    for text in ("c <> ')'", "c > 1 /* ) */", "(c > 1) or (c < 0)"):
        assert mapping._fragment(text, "duckdb") == text
    with pytest.raises(ValueError, match="do not match"):
        mapping._fragment("(c > 1", "duckdb")
