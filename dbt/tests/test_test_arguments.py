"""A test's arguments mean what dbt's macro makes of them (#4530)."""

from __future__ import annotations

import dataclasses

import pytest
import sverify as sv

from sverify_dbt import mapping
from sverify_dbt.manifest import Test, load

MODELS = """\
version: 2
models:
  - name: m
    columns:
      - name: a
        data_tests:
          - not_null: {arguments: {column_name: b}}
          - relationships: {arguments: {to: "'main.p'", field: id}}
      - name: b
        data_tests:
          - relationships: {arguments: {to: ref('p'), field: id}}
      - name: c
        data_tests:
          - not_null: {config: {limit: 0}}
    data_tests:
      - not_null: {arguments: {column_name: "lower(c)"}}
  - name: p
"""


@pytest.fixture
def tests(make_project) -> dict[str, Test]:
    root = make_project(
        {
            "models/_models.yml": MODELS,
            "models/m.sql": "select 1 as a, 2 as b, 'x' as c\n",
            "models/p.sql": "select 1 as id\n",
        }
    )
    return {t.short: t for t in load(root).tests.values()}


def _conds(test: Test, side: str = "requires") -> mapping.Mapped:
    return mapping.test_conditions(test, side=side, table_of={"model.tiny.p": "p"}.get)


def test_the_column_is_the_one_dbt_tests(tests: dict[str, Test]) -> None:
    """`column: a` with `column_name: b` runs `where b is null` (Q12)."""
    assert _conds(tests["not_null(b)"]).conditions == ["b IS NOT NULL"]
    assert "not_null(a)" not in tests


def test_a_column_name_that_is_an_expression_is_no_column(tests: dict[str, Test]) -> None:
    """`lower(c)` is SQL; read as a column it would be a model column of that
    very name (Q32)."""
    test = next(t for t in tests.values() if t.column_is_expression)
    got = _conds(test, "ensures")
    assert got.conditions == [] and "no column name" in (got.reason or "")


def test_the_parent_is_the_relation_the_test_names(tests: dict[str, Test]) -> None:
    """A literal table name is no relation of the project: the test was read
    as the child's own key (Q10)."""
    literal = next(t for t in tests.values() if t.kwargs.get("to") == "'main.p'")
    assert literal.parent is None
    got = _conds(literal)
    assert got.conditions == [] and "not a ref or a source" in (got.reason or "")
    named = next(t for t in tests.values() if t.kwargs.get("to") == "ref('p')")
    assert named.parent == "model.tiny.p"
    assert _conds(named).conditions == [sv.references("b", to=("p", "id"))]


def test_a_test_with_limit_zero_blocks_nothing(tests: dict[str, Test]) -> None:
    """dbt keeps no failing row of a `limit: 0` test, so it never fails (Q1)."""
    limited = next(t for t in tests.values() if t.limit == 0)
    assert not limited.blocks
    assert all(t.blocks for t in tests.values() if t.limit is None and t.severity == "error")


def _t(kind: str, column: str | None = "c", **kwargs) -> Test:
    return Test("test.p.x", "x", kind, kwargs, "model.p.m", column, ["model.p.m"])


def test_pk_table_name_comes_before_to() -> None:
    """dbt_constraints' macro reads `pk_table_name or to` (Q11)."""
    fk = _t("dbt_constraints.foreign_key", to="source('raw', 'other')", pk_table_name="ref('p')")
    assert fk.parent_argument == "ref('p')"


@pytest.mark.parametrize(
    "test",
    [
        _t("dbt_expectations.expect_table_columns_to_match_set", None, column_list="abc"),
        _t("dbt_expectations.expect_table_columns_to_contain_set", None, column_list="abc"),
    ],
)
def test_a_string_for_a_list_is_refused(test: Test) -> None:
    """The macro maps over a string character by character (Q33)."""
    got = _conds(test, "ensures")
    assert got.schema is None and "no list" in (got.reason or "")


@pytest.mark.parametrize(
    ("kind", "arg", "value"),
    [
        ("expect_column_values_to_match_like_pattern_list", "like_pattern_list", "ab"),
        ("expect_column_values_to_match_regex_list", "regex_list", "ab"),
        ("expect_column_values_to_match_like_pattern", "like_pattern", ["a", "b"]),
    ],
)
def test_a_pattern_argument_of_the_wrong_shape_is_refused(kind: str, arg: str, value) -> None:
    """dbt-expectations loops over a list, and reads a string as its characters (Q34)."""
    got = _conds(_t(f"dbt_expectations.{kind}", **{arg: value}), "ensures")
    assert got.conditions == [] and arg in (got.reason or "")


@pytest.mark.parametrize("value", ["it's", "it''s"])
def test_a_quote_in_a_value_is_refused(value: str) -> None:
    """dbt writes `'{{ value }}'` unescaped: `it''s` is the string it's, and
    `it's` no SQL, in its query (Q14)."""
    got = _conds(_t("accepted_values", values=[value]), "ensures")
    assert got.conditions == [] and "quote" in (got.reason or "")


def test_unquoted_values_are_read_as_the_dialect_reads_them() -> None:
    """Spark's `"a"` is a string there and a column in DuckDB (Q43)."""
    test = Test(
        "test.p.x",
        "x",
        "accepted_values",
        {"values": ['"a"'], "quote": False},
        "model.p.m",
        "c",
        [],
        dialect="spark",
    )
    got = mapping.test_conditions(test, side="ensures", table_of=lambda _: None)
    assert got.conditions == ["c IS NULL OR (c IN ('a'))"]


@pytest.mark.parametrize(
    ("trim", "expected"),
    [(True, "trim(c) <> ''"), (1, "trim(c) <> ''"), (False, "c <> ''"), ("true", "c <> ''")],
)
def test_trim_whitespace_is_true_only_where_the_macro_says(trim, expected: str) -> None:
    """The macro tests `trim_whitespace == true` (Q44)."""
    got = _conds(_t("dbt_utils.not_empty_string", trim_whitespace=trim), "requires")
    assert got.conditions == [f"c IS NULL OR ({expected})"]


def test_a_strict_row_count_is_one_below_the_next_integer() -> None:
    """`count < 5.5` allows 5 rows (Q26)."""
    be = "dbt_expectations.expect_table_row_count_to_be_between"
    got = _conds(_t(be, None, max_value=5.5, strictly=True))
    assert got.conditions == [sv.max_rows(5)]
    assert _conds(_t(be, None, max_value=5.5)).conditions == [sv.max_rows(5)]


def test_an_open_end_is_a_constant() -> None:
    """Two open rows with different `cap` values pass `lo < cap` and break
    `non_overlapping` (Q25)."""
    ranges = Test(
        "test.p.r",
        "r",
        "dbt_utils.mutually_exclusive_ranges",
        {"lower_bound_column": "lo", "upper_bound_column": "coalesce(hi, cap)"},
        "model.p.m",
        None,
        ["model.p.m"],
    )
    below = _t("dbt_utils.expression_is_true", None, expression="lo < cap")
    got = mapping.test_conditions(
        ranges, side="requires", table_of=lambda _: None, siblings=[below]
    )
    assert got.conditions == [] and "constant" in (got.reason or "")
    const = dataclasses.replace(
        ranges,
        kwargs={**ranges.kwargs, "upper_bound_column": "coalesce(hi, timestamp '9999-12-31')"},
    )
    below = _t("dbt_utils.expression_is_true", None, expression="lo < timestamp '9999-12-31'")
    got = mapping.test_conditions(const, side="requires", table_of=lambda _: None, siblings=[below])
    assert got.conditions == [sv.non_overlapping("lo", "hi", by=())]


def test_thresholds_apply_to_a_test_of_column_names() -> None:
    """With no failing row `count(*)` is 0, which `error_if: "< 5"` fails (Q15)."""
    test = _t(
        "dbt_expectations.expect_table_column_count_to_equal",
        None,
        value=2,
    )
    test.error_if = "< 5"
    test.fail_calc = "sum(1)"
    got = _conds(test, "ensures")
    assert got.schema is None and got.conditions == [] and "fail_calc" in (got.reason or "")
    test.fail_calc = "count(*)"
    got = _conds(test, "ensures")
    assert got.schema is None and "fails when every row meets it" in (got.reason or "")


def test_a_column_test_expression_is_read_with_its_column_in_the_dialect() -> None:
    """`> 0` is no SQL alone, and `x > 0` is, in Spark's (Q42)."""
    got = mapping.test_conditions(
        Test(
            "test.p.x",
            "x",
            "dbt_utils.expression_is_true",
            {"expression": "> 0"},
            "model.p.m",
            "x y",
            [],
            dialect="spark",
        ),
        side="ensures",
        table_of=lambda _: None,
    )
    assert got.conditions == ['coalesce(("x y" > 0), TRUE)']


def test_a_foreign_key_through_an_ephemeral_model_is_read() -> None:
    """The parent is an input of the model that reads it through an ephemeral
    one: `table_of` names it (Q47)."""
    test = Test(
        "test.p.r",
        "r",
        "relationships",
        {"to": "ref('p')", "field": "id"},
        "model.p.i",
        "pid",
        ["model.p.p", "model.p.i"],
        parent="model.p.p",
    )
    got = mapping.test_conditions(test, side="requires", table_of={"model.p.p": "p"}.get)
    assert got.conditions == [sv.references("pid", to=("p", "id"))]


def test_a_quoted_field_is_a_name() -> None:
    """`field: '"id"'` names the column `id` (Q46)."""
    test = Test(
        "test.p.r",
        "r",
        "relationships",
        {"to": "ref('p')", "field": '"id"'},
        "model.p.i",
        "pid",
        ["model.p.p"],
        parent="model.p.p",
    )
    got = mapping.test_conditions(test, side="requires", table_of={"model.p.p": "p"}.get)
    assert got.conditions == [sv.references("pid", to=("p", "id"))]


def test_a_parent_read_through_an_ephemeral_model_is_an_input(make_project) -> None:
    """`table_of` names the parent of an input's foreign key when the model
    reads it inlined from an ephemeral model (Q47)."""
    from sverify_dbt.check import _Checker

    root = make_project(
        {
            "models/_sources.yml": """\
            version: 2
            sources:
              - name: raw
                schema: main
                tables:
                  - name: regions
                    columns: [{name: r, data_type: integer}]
                  - name: nations
                    columns:
                      - name: r
                        data_type: integer
                        data_tests:
                          - relationships:
                              arguments: {to: "source('raw', 'regions')", field: r}
            """,
            "models/e.sql": "{{ config(materialized='ephemeral') }}\n"
            "select r from {{ source('raw', 'regions') }}\n",
            "models/d.sql": "select n.r from {{ source('raw', 'nations') }} n\n"
            "join {{ ref('e') }} g on n.r = g.r\n",
        }
    )
    project = load(root)
    checker = _Checker(project, 0)
    d = next(m for m in project.models if m.name == "d")
    inputs = checker._inputs(d)
    for r in inputs:  # `_model` has made them tables before it reads their tests
        assert checker._ensure_relation(r) is None
    requires, _ = checker._requires(inputs)
    assert [c for cs in requires.values() for c in cs if not isinstance(c, str)] == [
        sv.references("r", to=("regions", "r"))
    ]


TRUE = "dbt_utils.expression_is_true"


@pytest.mark.parametrize("side", ["requires", "ensures"])
@pytest.mark.parametrize(
    "test",
    [
        _t("not_null"),
        _t("dbt_utils.accepted_range", min_value=0),
        _t("dbt_expectations.expect_column_values_to_be_between", min_value=0),
        _t("dbt_constraints.primary_key"),
        _t("dbt_expectations.expect_table_row_count_to_be_between", None, max_value=5),
    ],
    ids=lambda t: t.kind,
)
def test_an_argument_the_mapping_does_not_know_is_refused(test: Test, side: str) -> None:
    """It may change what the test checks, as `condition` did (#6554)."""
    given = {"column_name": "c", "name": "x", "config": {}, "severity": "warn", "where": None}
    assert _conds(dataclasses.replace(test, kwargs={**test.kwargs, **given}), side).conditions
    got = _conds(dataclasses.replace(test, kwargs={**test.kwargs, "only_new": True}), side)
    assert got.conditions == [] and "does not read its argument only_new" in (got.reason or "")


def test_an_unknown_argument_of_a_test_of_column_names_is_refused() -> None:
    test = _t("dbt_expectations.expect_table_column_count_to_equal", None, value=2, only_new=1)
    got = _conds(test, "ensures")
    assert got.schema is None and "only_new" in (got.reason or "")


def test_a_projects_own_test_is_refused_for_its_macro() -> None:
    test = dataclasses.replace(_t("not_null", only_new=1), macro="macro.shop.test_not_null")
    assert "dbt runs macro.shop.test_not_null for it" in (_conds(test).reason or "")


def test_a_condition_filters_the_rows() -> None:
    """dbt-utils before 1.0 tests only the rows that meet it (#6554)."""
    test = _t(TRUE, None, expression="a > 0", condition="paid or b = 1")
    want = "NOT coalesce((paid or b = 1), FALSE) OR (coalesce((a > 0), TRUE))"
    assert _conds(test).conditions == [want]
    both = dataclasses.replace(test, where="b > 1")
    [cond] = _conds(both).conditions
    assert "(b > 1) AND (paid or b = 1)" in cond
    for bad in ("", True, ["paid"]):
        got = _conds(_t(TRUE, None, expression="a > 0", condition=bad))
        assert got.conditions == [] and "condition" in (got.reason or "")


@pytest.mark.parametrize(
    ("on_model", "status"),
    [
        ({}, "not_proved"),
        ({"condition": "paid"}, "proved"),
        ({"condition": "nowhere"}, "not_checked"),
    ],
    ids=["the-issue", "same", "no-such-column"],
)
def test_a_condition_of_a_source_says_nothing_of_the_other_rows(
    make_project, on_model: dict[str, str], status: str
) -> None:
    import json

    import sverify_dbt

    root = make_project({"models/m.sql": "select 1 as id\n"})
    path = root / "target" / "manifest.json"
    manifest = json.loads(path.read_text())
    src, model = "source.tiny.raw.o", "model.tiny.m"

    def test(on: str, **kwargs: str) -> dict:
        return {
            "resource_type": "test",
            "name": f"expression_is_true_{on.split('.')[-1]}",
            "attached_node": on,
            "column_name": None,
            "depends_on": {"nodes": [on], "macros": ["macro.dbt_utils.test_expression_is_true"]},
            "test_metadata": {
                "name": "expression_is_true",
                "namespace": "dbt_utils",
                "kwargs": {"expression": "amount > 0", **kwargs},
            },
            "config": {},
        }

    manifest["sources"] = {
        src: {
            "resource_type": "source",
            "name": "o",
            "source_name": "raw",
            "relation_name": "o",
            "columns": {
                "amount": {"name": "amount", "data_type": "integer"},
                "paid": {"name": "paid", "data_type": "boolean"},
            },
        }
    }
    node = manifest["nodes"][model]
    node["compiled_code"] = "select amount, paid from o"
    node["depends_on"] = {"nodes": [src], "macros": []}
    manifest["nodes"] |= {
        "test.tiny.s": test(src, condition="paid"),
        "test.tiny.m": test(model, **on_model),
    }
    path.write_text(json.dumps(manifest))
    [m] = sverify_dbt.check(root, counterexamples=0).models
    assert m.refused is None
    assert [t.status for t in m.tests] == [status], m.tests


@pytest.mark.parametrize("name", ['"ID"', "`ID`", 'a"b'])
@pytest.mark.parametrize(
    ("kind", "argument"),
    [
        ("dbt_utils.unique_combination_of_columns", "combination_of_columns"),
        ("dbt_expectations.expect_compound_columns_to_be_unique", "column_list"),
        ("dbt_constraints.unique_key", "column_names"),
        ("dbt_constraints.primary_key", "column_name"),
    ],
)
def test_a_name_in_quotes_is_not_quoted_again(kind: str, argument: str, name: str) -> None:
    """With `quote_columns: true` dbt asks for `""ID""` (#6541)."""
    value = name if argument == "column_name" else [name]
    column = name.strip('"`') if argument == "column_name" else None
    plain = _t(kind, column, **{argument: value})
    assert _conds(plain, "ensures").conditions
    quoted = dataclasses.replace(plain, kwargs={**plain.kwargs, "quote_columns": True})
    got = _conds(quoted, "ensures")
    assert got.conditions == [] and "in quotes once more" in (got.reason or "")
