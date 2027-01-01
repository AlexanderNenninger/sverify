"""dbt projects on Snowflake, checked by sverify-dbt through this package's front-end
(#3262): made-up `manifest.json` and `catalog.json` files, no dbt and no account."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

sverify_dbt = pytest.importorskip("sverify_dbt")

from sverify_dbt import adapters  # noqa: E402

V12 = "https://schemas.getdbt.com/dbt/manifest/v12.json"
SRC, STG = "source.shop.raw.orders", "model.shop.stg_orders"

#: The columns as dbt-snowflake's catalog lists them: names in upper case, no scale.
CATALOG = {"ID": "NUMBER", "AMOUNT": "NUMBER", "STATUS": "TEXT", "PLACED_AT": "TIMESTAMP_NTZ"}
YAML = {"id": "number(38,0)", "amount": "number(12,2)", "status": None}


def _columns(types: dict[str, Any]) -> dict[str, Any]:
    return {c: t if isinstance(t, dict) else {"data_type": t} for c, t in types.items()}


def _test(on: str, kind: str, column: str | None = None, **kwargs: Any) -> dict[str, Any]:
    ns, _, base = kind.rpartition(".")
    return {
        "resource_type": "test",
        "name": f"{base}_{column}",
        "attached_node": on,
        "column_name": column,
        "depends_on": {"nodes": [on], "macros": [f"macro.{ns or 'dbt'}.test_{base}"]},
        "test_metadata": {"name": base, "namespace": ns or None, "kwargs": kwargs},
        "config": {},
    }


def _model(name: str, sql: str, *reads: str, **kw: Any) -> dict[str, Any]:
    contract = kw.pop("contract", None)
    config = {"materialized": kw.pop("materialized", "table")}
    if contract is not None:
        config["contract"] = {"enforced": True}
    return {
        "resource_type": "model",
        "name": name,
        "original_file_path": f"models/{name}.sql",
        "relation_name": f"ANALYTICS.PUBLIC.{name}",
        "compiled_code": sql,
        "depends_on": {"nodes": list(reads)},
        "config": config,
        "columns": _columns(contract or {}),
        **kw,
    }


def _check(
    root: Path,
    models: list[dict[str, Any]],
    tests: list[dict[str, Any]] = [],  # noqa: B006
    *,
    yaml: dict[str, Any] = YAML,
    catalog: dict[str, str] | None = CATALOG,
    listed: dict[str, dict[str, str]] = {},  # noqa: B006
    nodes: dict[str, Any] | None = None,
    counterexamples: int = 0,
) -> Any:
    """What `sverify-dbt check` says of a project with one source, `raw.orders`, and `models`,
    by model name. The catalog has the source's columns as `catalog` and those of the models
    in `listed`."""
    source = {
        "resource_type": "source",
        "name": "orders",
        "source_name": "raw",
        "relation_name": "RAW.PUBLIC.orders",
        "columns": _columns(yaml),
    }
    manifest = {
        "metadata": {
            "dbt_schema_version": V12,
            "adapter_type": "snowflake",
            "project_name": "shop",
        },
        "nodes": {f"model.shop.{m['name']}": m for m in models}
        | {f"test.shop.{i}": t for i, t in enumerate(tests)}
        | (nodes or {}),
        "sources": {SRC: source},
    }
    target = root / "target"
    target.mkdir()
    (target / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if catalog is not None:

        def table(types: dict[str, str]) -> dict[str, Any]:
            rows = enumerate(types.items())
            return {"columns": {c: {"name": c, "type": t, "index": i} for i, (c, t) in rows}}

        tables = {f"model.shop.{m}": table(types) for m, types in listed.items()}
        (target / "catalog.json").write_text(
            json.dumps({"nodes": tables, "sources": {SRC: table(catalog)}}), encoding="utf-8"
        )
    return {m.name: m for m in sverify_dbt.check(root, counterexamples=counterexamples).models}


SELECT = "select id, amount, status from RAW.PUBLIC.orders where amount > 0"
KEYS = [_test(SRC, "not_null", "id"), _test(SRC, "unique", "id")]


def _statuses(model: Any) -> dict[str, str]:
    return {t.label: t.status for t in model.tests}


def test_a_project_is_checked_at_the_yamls_types(tmp_path: Path) -> None:
    """The catalog lists each number as NUMBER; the YAML has its precision and scale."""
    res = _check(
        tmp_path,
        [
            _model("stg_orders", SELECT, SRC),
            _model(
                "totals",
                "select status, count(*) as n from ANALYTICS.PUBLIC.stg_orders group by status",
                STG,
            ),
        ],
        [
            *KEYS,
            _test(STG, "not_null", "id"),
            _test(STG, "unique", "id"),
            _test(STG, "dbt_utils.accepted_range", "amount", min_value=0, inclusive=False),
            _test(STG, "dbt_utils.expression_is_true", None, expression="amount >= 0.01"),
            _test(STG, "not_null", "status"),
            _test("model.shop.totals", "unique", "status"),
            _test("model.shop.totals", "dbt_utils.accepted_range", "n", min_value=1),
        ],
    )
    stg, totals = res["stg_orders"], res["totals"]
    assert (stg.refused, totals.refused) == (None, None)
    assert stg.types == {"ID": "DECIMAL(38, 0)", "AMOUNT": "DECIMAL(12, 2)", "STATUS": "VARCHAR"}
    assert _statuses(stg) == {
        "not_null(id)": "proved",
        "unique(id)": "proved",
        "dbt_utils.accepted_range(amount)": "proved",
        "dbt_utils.expression_is_true(amount >= 0.01)": "proved",
        "not_null(status)": "not_proved",
    }
    assert _statuses(totals) == {
        "unique(status)": "proved",
        "dbt_utils.accepted_range(n)": "proved",
    }


# -- a number without its scale -----------------------------------------------


@pytest.mark.parametrize(
    ("catalog", "yaml", "listed"),
    [
        (CATALOG, {}, "ID (NUMBER), AMOUNT (NUMBER)"),
        (CATALOG, {"id": "integer", "amount": "number"}, "AMOUNT (NUMBER)"),
        (CATALOG, {"id": "bigint", "amount": "decimal"}, "AMOUNT (NUMBER)"),
        (CATALOG, {"id": "number(38,0)", "amount": "float"}, "AMOUNT (NUMBER)"),
        (CATALOG, {"id": "number(38,0)", "amount": "varchar"}, "AMOUNT (NUMBER)"),
        (None, {"id": "number(9,0)", "amount": "numeric", "status": "text"}, "AMOUNT (numeric)"),
    ],
)
def test_a_number_without_its_scale_is_refused_by_name(
    tmp_path: Path, catalog: Any, yaml: Any, listed: str
) -> None:
    """Never NUMBER(38,0): a value 0.5 would be read as a whole number."""
    [stg] = _check(
        tmp_path, [_model("stg_orders", SELECT, SRC)], catalog=catalog, yaml=yaml
    ).values()
    assert stg.refused == (
        "sverify cannot check it: it uses AMOUNT of source('raw', 'orders'), whose type is given "
        "without precision and scale; write the full type in its YAML, such as `data_type: "
        "number(12,2)`, also where catalog.json lists the column. Columns of source('raw', "
        f"'orders') without them: {listed}"
    )


def test_a_column_named_like_a_type_is_not_the_one_refused(tmp_path: Path) -> None:
    """The refusal of `v` names its type, `TIME`, which is also a column here."""
    [stg] = _check(
        tmp_path,
        [_model("stg_orders", "select v = v as e from RAW.PUBLIC.orders", SRC)],
        catalog={"TIME": "NUMBER", "V": "TIME"},
        yaml={},
    ).values()
    assert "the column V of" in stg.refused and "TIME (NUMBER)" not in stg.refused


def test_a_model_passes_on_a_column_that_is_not_read(tmp_path: Path) -> None:
    """Its `not_null` holds through two models, and its types are the listed ones."""
    columns = {"ID": "NUMBER(38,0)", "PAYLOAD": "VARIANT", "SEEN": "TIMESTAMP_TZ(9)"}
    down = "model.shop.down"
    res = _check(
        tmp_path,
        [
            _model("stg_orders", "select * from RAW.PUBLIC.orders where seen is not null", SRC),
            _model("down", "select id, payload, seen from ANALYTICS.PUBLIC.stg_orders", STG),
        ],
        [
            _test(SRC, "not_null", "payload"),
            _test(STG, "not_null", "payload"),
            _test(STG, "not_null", "seen"),
            _test(down, "not_null", "payload"),
            _test(down, "not_null", "seen"),
            _test(down, "unique", "seen"),
        ],
        catalog=columns,
        yaml={},
    )
    assert res["down"].types == {
        "ID": "DECIMAL(38, 0)",
        "PAYLOAD": "VARIANT",
        "SEEN": "TIMESTAMP_TZ(9)",
    }
    assert [t.status for t in res["stg_orders"].tests] == ["proved"] * 2
    assert [(t.status, t.skippable) for t in res["down"].tests[:2]] == [("proved", True)] * 2
    assert res["down"].tests[2].status != "proved"


def test_a_number_without_its_scale_may_stay_unused(tmp_path: Path) -> None:
    """A staging model's first CTE selects every column of its source."""
    sql = (
        "with orders as (select * from RAW.PUBLIC.orders), renamed as (select status as state, "
        "placed_at from orders) select * from renamed"
    )
    tests = [
        _test(SRC, "dbt_utils.accepted_range", "amount", min_value=0),
        _test(SRC, "accepted_values", "status", values=["open", "paid"]),
        _test(STG, "accepted_values", "state", values=["open", "paid"]),
    ]
    [stg] = _check(tmp_path, [_model("stg_orders", sql, SRC)], tests, yaml={}).values()
    assert stg.refused is None
    assert stg.types == {"STATE": "VARCHAR", "PLACED_AT": "TIMESTAMP(9)"}
    assert _statuses(stg) == {"accepted_values(state)": "proved"}
    [left_out] = stg.not_assumed
    assert "accepted_range(amount)" in left_out and "precision and scale" in left_out


@pytest.mark.parametrize("name", ["int", "INTEGER", "bigint", "smallint", "tinyint", "byteint"])
def test_an_integer_type_beside_the_catalogs_number_has_scale_0(tmp_path: Path, name: str) -> None:
    yaml = {**YAML, "id": name}
    [stg] = _check(tmp_path, [_model("stg_orders", SELECT, SRC)], yaml=yaml).values()
    assert stg.types["ID"] == "DECIMAL(38, 0)"


@pytest.mark.parametrize(
    "name", ["fixed", "int8", "int64", "long", "hugeint", "number()", "numeric", "dec"]
)
def test_a_name_that_states_no_scale_is_no_answer(tmp_path: Path, name: str) -> None:
    """SQLGlot parses each to the type of a number with scale 0."""
    yaml = {**YAML, "id": name}
    [stg] = _check(tmp_path, [_model("stg_orders", SELECT, SRC)], yaml=yaml).values()
    assert "it uses ID of" in stg.refused
    assert "write the full type in its YAML" in stg.refused


def test_arithmetic_needs_a_bound_at_38_digits(tmp_path: Path) -> None:
    """`id + 1` of a `NUMBER(38,0)` may have a 39th digit, unless a source test bounds it."""
    sql = "select id + 1 as next_id, amount * 2 as twice from RAW.PUBLIC.orders"
    tests = [_test(SRC, "not_null", c) for c in ("id", "amount")]
    tests.append(_test(STG, "not_null", "next_id"))
    bound = _test(SRC, "dbt_utils.accepted_range", "id", min_value=0, max_value=10**12)
    for name, given, status in (("a", tests, "not_proved"), ("b", [*tests, bound], "proved")):
        (tmp_path / name).mkdir()
        model = _check(tmp_path / name, [_model("stg_orders", sql, SRC)], given)["stg_orders"]
        assert model.refused is None
        assert {t.label: t.status for t in model.tests} == {"not_null(next_id)": status}


def test_the_catalogs_full_type_wins(tmp_path: Path) -> None:
    catalog = {"ID": "NUMBER(38,0)", "AMOUNT": "NUMBER(20,4)", "STATUS": "TEXT"}
    [stg] = _check(tmp_path, [_model("stg_orders", SELECT, SRC)], catalog=catalog).values()
    assert stg.types["AMOUNT"] == "DECIMAL(20, 4)"


@pytest.mark.parametrize(
    ("t", "incomplete"),
    [
        *(("NUMBER", True), ("decimal", True), ("NUMBER(12,2)", False), ("number(12)", False)),
        *(("INTEGER", False), ("TEXT", False), ("TIMESTAMP_NTZ", False), ("FLOAT", False)),
        *(("VARIANT", False), ("BINARY", False), ("TIMESTAMP_LTZ", False), ("no type", False)),
    ],
)
def test_the_types_that_lack_their_digits(t: str, incomplete: bool) -> None:
    assert adapters.engine("snowflake").incomplete(t) is incomplete


# -- a timestamp's precision (F684) -------------------------------------------

STAMPED = "select id, placed_at from RAW.PUBLIC.orders"
CHECKS = "= cast(placed_at as timestamp_ntz(6))"


def _stamped(root: Path, declared: str | None, listed: str | None = None, *tests: Any) -> Any:
    """`stg_orders` over a source whose YAML declares `placed_at`, listed in the catalog."""
    root.mkdir(exist_ok=True)
    yaml = {**YAML, "status": "text", "placed_at": declared}
    catalog = {**CATALOG, "PLACED_AT": listed} if listed else None
    return _check(
        root, [_model("stg_orders", STAMPED, SRC)], list(tests), yaml=yaml, catalog=catalog
    )["stg_orders"]


@pytest.mark.parametrize("digits", [0, 3, 6])
@pytest.mark.parametrize("listed", ["TIMESTAMP_NTZ", None])
def test_the_yamls_precision_stands_where_the_catalog_has_none(
    tmp_path: Path, digits: int, listed: str | None
) -> None:
    stg = _stamped(tmp_path, f"timestamp_ntz({digits})", listed)
    assert stg.types["PLACED_AT"] == f"TIMESTAMP({digits})"
    [note] = stg.notes
    assert "it assumes that placed_at of source('raw', 'orders')" in note
    assert "is wrong" in note
    assert f'dbt_utils.expression_is_true: {{arguments: {{expression: "{CHECKS}"}}}}' in note


@pytest.mark.parametrize(
    "declared", ["timestamp_ntz", "timestamp_ntz(9)", "timestamp_ltz(6)", None]
)
def test_a_timestamp_without_a_precision_keeps_its_nanoseconds(
    tmp_path: Path, declared: str | None
) -> None:
    stg = _stamped(tmp_path, declared, "TIMESTAMP_NTZ")
    assert stg.types["PLACED_AT"] == "TIMESTAMP(9)" and stg.notes == []


def test_the_catalogs_precision_comes_first(tmp_path: Path) -> None:
    finer = _stamped(tmp_path / "a", "timestamp_ntz(6)", "TIMESTAMP_NTZ(9)")
    assert "TIMESTAMP_NTZ(9) in target/catalog.json and timestamp_ntz(6) in its" in finer.refused
    coarser = _stamped(tmp_path / "b", "timestamp_ntz(6)", "TIMESTAMP_NTZ(3)")
    assert coarser.types["PLACED_AT"] == "TIMESTAMP(3)" and coarser.notes == []


def test_a_model_that_leaves_the_column_out_rests_on_nothing(tmp_path: Path) -> None:
    """Neither a note nor a refusal, and `COUNT(*)` reads no column."""
    sql = "select id, count(*) as n from RAW.PUBLIC.orders group by id"
    for i, listed in enumerate(("TIMESTAMP_NTZ", "TIMESTAMP_NTZ(9)")):
        (tmp_path / str(i)).mkdir()
        [stg] = _check(
            tmp_path / str(i),
            [_model("stg_orders", sql, SRC)],
            yaml={**YAML, "placed_at": "timestamp_ntz(6)"},
            catalog={**CATALOG, "PLACED_AT": listed},
        ).values()
        assert stg.refused is None and stg.notes == []


@pytest.mark.parametrize(
    "sql",
    [
        "select id from RAW.PUBLIC.orders join ANALYTICS.PUBLIC.dim using (placed_at)",
        "select id from RAW.PUBLIC.orders left join ANALYTICS.PUBLIC.dim using (PLACED_AT)",
        "select id from RAW.PUBLIC.orders natural join ANALYTICS.PUBLIC.dim",
        "select a, b from RAW.PUBLIC.orders as o (a, b)",
        "select a from RAW.PUBLIC.orders as o (a, b)",
    ],
)
def test_a_column_used_without_a_name_of_its_own_is_noted(tmp_path: Path, sql: str) -> None:
    dim = _model("dim", "select placed_at from RAW.PUBLIC.orders group by placed_at", SRC)
    top = _model("top", sql, SRC, "model.shop.dim")
    yaml = {"id": "number(9,0)", "placed_at": "timestamp_ntz(6)"}
    res = _check(tmp_path, [dim, top], yaml=yaml, catalog=None)
    assert res["top"].refused is None
    assert ["placed_at of source('raw', 'orders')" in n for n in res["top"].notes] == [True]


@pytest.mark.parametrize(
    ("name", "digits"), [("datetime", 9), ("datetime(9)", 9), ("datetime(6)", 6)]
)
def test_datetime_is_timestamp_ntz(tmp_path: Path, name: str, digits: int) -> None:
    stg = _stamped(tmp_path, name)
    assert stg.types["PLACED_AT"] == f"TIMESTAMP({digits})" and len(stg.notes) == (digits == 6)


def test_the_offered_test_replaces_the_note(tmp_path: Path) -> None:
    kind = "dbt_utils.expression_is_true"
    test = _test(SRC, kind, "placed_at", expression=CHECKS)
    stg = _stamped(tmp_path / "a", "timestamp_ntz(6)", "TIMESTAMP_NTZ", test)
    assert stg.notes == [] and stg.not_assumed == []
    # One that only warns lets the build go on.
    warns = {**test, "config": {"severity": "warn"}}
    stg = _stamped(tmp_path / "b", "timestamp_ntz(6)", "TIMESTAMP_NTZ", warns)
    assert len(stg.notes) == 1
    other = _test(SRC, kind, "placed_at", expression="= cast(placed_at as timestamp_ntz(9))")
    stg = _stamped(tmp_path / "c", "timestamp_ntz(6)", "TIMESTAMP_NTZ", other)
    assert len(stg.notes) == 1


def test_a_group_and_a_join_on_the_column_are_proved(tmp_path: Path) -> None:
    """As over a column that the catalog lists with six digits."""
    sql = (
        "with days as (select placed_at, count(*) as n from RAW.PUBLIC.orders group by placed_at) "
        "select o.id, o.placed_at, d.n from RAW.PUBLIC.orders o join days d "
        "on o.placed_at = d.placed_at"
    )
    tests = [*KEYS, *(_test(STG, k, "id") for k in ("not_null", "unique"))]
    tests.append(_test(STG, "not_null", "placed_at"))
    got = []
    for listed in ("TIMESTAMP_NTZ", "TIMESTAMP_NTZ(6)"):
        (tmp_path / listed).mkdir()
        [stg] = _check(
            tmp_path / listed,
            [_model("stg_orders", sql, SRC)],
            tests,
            yaml={**YAML, "placed_at": "timestamp_ntz(6)"},
            catalog={**CATALOG, "PLACED_AT": listed},
        ).values()
        got.append((stg.refused, stg.types, _statuses(stg)))
    assert got[0] == got[1]
    assert got[0][0] is None and set(got[0][2].values()) == {"proved"}


def test_a_models_yaml_gives_no_precision(tmp_path: Path) -> None:
    """A model's column has the type of its SELECT."""
    stg = _model("stg_orders", STAMPED, SRC)
    stg["columns"] = _columns({"placed_at": "timestamp_ntz(6)"})
    top = _model("top", "select placed_at from ANALYTICS.PUBLIC.stg_orders", STG)
    res = _check(tmp_path, [stg, top])
    assert res["top"].types == {"PLACED_AT": "TIMESTAMP(9)"} and res["top"].notes == []


# -- names --------------------------------------------------------------------


def test_columns_that_differ_in_case_are_refused(tmp_path: Path) -> None:
    sql = "select status from RAW.PUBLIC.orders"
    res = _check(tmp_path, [_model("stg_orders", sql, SRC)], catalog={**CATALOG, "id": "TEXT"})
    assert "differ only in case" in res["stg_orders"].refused


QUOTED = 'select amount as "Total", status from RAW.PUBLIC.orders where amount is not null'


@pytest.mark.parametrize(
    ("column", "proved"),
    [('"Total"', True), ("Total", False), ("total", False), ('"TOTAL"', False)],
)
def test_a_test_reads_a_quoted_column_by_its_name(
    tmp_path: Path, column: str, proved: bool
) -> None:
    test = _test(STG, "not_null", column_name=column)
    [stg] = _check(tmp_path, [_model("stg_orders", QUOTED, SRC)], [test]).values()
    assert list(stg.types) == ["Total", "STATUS"]
    [t] = stg.tests
    assert t.skippable is proved
    if not proved:
        assert "another name in Snowflake" in t.why


@pytest.mark.parametrize("quote", [None, False, True])
@pytest.mark.parametrize(
    ("kind", "argument"),
    [
        ("dbt_utils.unique_combination_of_columns", "combination_of_columns"),
        ("dbt_expectations.expect_compound_columns_to_be_unique", "column_list"),
        ("dbt_constraints.unique_key", "column_names"),
        ("dbt_constraints.primary_key", "column_name"),
    ],
)
@pytest.mark.parametrize("made", ["K", "k"])
def test_quote_columns_asks_for_the_names_as_written(
    tmp_path: Path, kind: str, argument: str, made: str, quote: bool | None
) -> None:
    """`quote_columns: true` with `[k]` asks for `"k"`, which a model with `K` lacks (#6541)."""
    kwargs: dict[str, Any] = {argument: "k" if argument == "column_name" else ["k"]}
    if quote is not None:
        kwargs["quote_columns"] = quote
    sql = f'select id as "{made}", status from RAW.PUBLIC.orders'
    [stg] = _check(
        tmp_path, [_model("stg_orders", sql, SRC)], [*KEYS, _test(STG, kind, **kwargs)]
    ).values()
    assert stg.refused is None
    [t] = stg.tests
    assert t.skippable is (made == ("k" if quote else "K")), t.why
    if not t.skippable:
        assert ("so write K there" if quote else "`quote_columns: true`") in t.why


@pytest.mark.parametrize(
    ("kwargs", "read"),
    [
        ({"like_pattern": '"%'}, True),
        ({"like_pattern": "status"}, True),
        ({"like_pattern": "x%", "row_condition": "\"status\" = 'x'"}, False),
        ({"like_pattern": "x%", "row_condition": '"STATUS" = \'a"b\''}, True),
    ],
)
def test_a_pattern_holds_no_names(tmp_path: Path, kwargs: dict[str, Any], read: bool) -> None:
    """A pattern with one quote in it stopped the whole check."""
    kind = "dbt_expectations.expect_column_values_to_match_like_pattern"
    models = [_model("stg_orders", "select id, status from RAW.PUBLIC.orders", SRC)]
    test = _test(STG, kind, "status", column_name="status", **kwargs)
    [stg] = _check(tmp_path, models, [test]).values()
    [t] = stg.tests
    assert ("another name" not in (t.why or "")) is read, t.why


@pytest.mark.parametrize(
    ("kwargs", "read"),
    [
        ({"values": ['"id"'], "quote": False}, False),
        ({"values": ["ID"], "quote": False}, True),
        ({"values": ["id"], "quote": False}, True),
        ({"values": ['"id"'], "quote": True}, True),
        ({"values": ['"id', "a"]}, True),
    ],
)
@pytest.mark.parametrize("kind", ["accepted_values", "dbt_utils.not_accepted_values"])
def test_a_value_is_a_name_only_as_sql(
    tmp_path: Path, kind: str, kwargs: dict[str, Any], read: bool
) -> None:
    """With `quote: false` dbt writes `"id"` into the query, which a model with `ID` lacks."""
    models = [_model("stg_orders", "select id, id as x from RAW.PUBLIC.orders", SRC)]
    test = _test(STG, kind, "x", column_name="x", **kwargs)
    [stg] = _check(tmp_path, models, [*KEYS, test]).values()
    [t] = stg.tests
    assert ("another name" not in (t.why or "")) is read, t.why
    assert read or not t.skippable


def test_a_name_with_one_quote_stops_no_check(tmp_path: Path) -> None:
    kwargs = {"combination_of_columns": ["id", 'sta"tus']}
    test = _test(STG, "dbt_utils.unique_combination_of_columns", **kwargs)
    models = [_model("stg_orders", 'select id, status as "sta""tus" from RAW.PUBLIC.orders', SRC)]
    [stg] = _check(tmp_path, models, [*KEYS, test]).values()
    assert "sverify cannot read its names" in stg.tests[0].why


@pytest.mark.parametrize("where", ['"Total" > 0', "total > 0"])
def test_the_where_of_a_test_reads_a_column_by_its_name(tmp_path: Path, where: str) -> None:
    test = _test(STG, "not_null", column_name='"Total"')
    test["config"]["where"] = where
    [stg] = _check(tmp_path, [_model("stg_orders", QUOTED, SRC)], [test]).values()
    assert [t.skippable for t in stg.tests] == [where.startswith('"')]


@pytest.mark.parametrize(
    ("sql", "read"),
    [
        ('select "Total" from ANALYTICS.PUBLIC.stg_orders', True),
        ("select * from ANALYTICS.PUBLIC.stg_orders", True),
        ('select "TOTAL" from ANALYTICS.PUBLIC.stg_orders', False),
        ("select total from ANALYTICS.PUBLIC.stg_orders", False),
        ("select status as total from ANALYTICS.PUBLIC.stg_orders", False),
        ('select "Total", status as "TOTAL" from ANALYTICS.PUBLIC.stg_orders', False),
    ],
)
def test_a_ref_keeps_the_case_of_a_quoted_column(tmp_path: Path, sql: str, read: bool) -> None:
    models = [_model("stg_orders", QUOTED, SRC), _model("down", sql, STG)]
    down = _check(tmp_path, models)["down"]
    assert (down.refused is None) is read
    if read:
        assert "Total" in down.types
    else:
        assert re.search("keeps the two apart|differ only in case", down.refused)


@pytest.mark.parametrize("listed", ["id", "ID"])
def test_a_source_has_the_names_of_its_catalog(tmp_path: Path, listed: str) -> None:
    """Snowflake shows a column made with a quoted name as it was written."""
    catalog = {("id" if c == "ID" else c): t for c, t in CATALOG.items()}
    sql = f'select "{listed}" as k from RAW.PUBLIC.orders'
    [stg] = _check(tmp_path, [_model("stg_orders", sql, SRC)], catalog=catalog).values()
    assert (stg.refused is None) is (listed == "id")


def test_a_yaml_may_state_a_quoted_name(tmp_path: Path) -> None:
    yaml = {**YAML, "status": "varchar", "id": {"data_type": "number(38,0)", "quote": True}}
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    model = _model("stg_orders", 'select "id" as k from RAW.PUBLIC.orders', SRC)
    [stg] = _check(tmp_path / "a", [model], yaml=yaml, catalog=None).values()
    assert stg.refused is None
    # `id` beside `"id"` is a second column.
    yaml["ID"] = "varchar"
    [stg] = _check(tmp_path / "b", [model], yaml=yaml, catalog=None).values()
    assert "keeps the two apart" in stg.refused


@pytest.mark.parametrize(
    "sql",
    [
        'select id from RAW.PUBLIC."orders"',
        'with "orders" as (select id from RAW.PUBLIC.orders) select id from orders',
        'with "c" as (select id from RAW.PUBLIC.orders), c as (select 1 as id) select id from c',
    ],
)
def test_a_table_in_another_case_is_another_table(tmp_path: Path, sql: str) -> None:
    [stg] = _check(tmp_path, [_model("stg_orders", sql, SRC)]).values()
    assert stg.refused


@pytest.mark.parametrize(
    "sql",
    [
        "select id from {}",
        "select o.id from {} as o",
        'select "{name}".id from {}',
        "with s as (select * from {}) select id from s",
        "with {name} as (select * from {}) select id from {name}",
        "with {name} as (select * from {}) select {name}.id from {name}",
        "select id from {} union all select a.id from {} as a",
        "select id from (select id from {}) as {name}",
    ],
)
@pytest.mark.parametrize("over", ["model", "source"])
def test_a_table_that_dbt_names_in_quotes_is_read(tmp_path: Path, sql: str, over: str) -> None:
    """dbt writes `"stg_orders"` under `quoting: identifier: true` (the review of #6529)."""
    if over == "model":
        table, name, reads = '"ANALYTICS"."PUBLIC"."stg_orders"', "stg_orders", STG
        nodes = None
    else:
        table, name, reads = '"RAW"."PUBLIC"."lines"', "lines", "source.shop.raw.lines"
        nodes = {
            reads: {
                "resource_type": "source",
                "name": "lines",
                "source_name": "raw",
                "relation_name": table,
                "columns": _columns({"id": "number(38,0)"}),
            }
        }
    query = sql.replace("{name}", name).replace("{}", table)
    models = [
        _model("stg_orders", SELECT, SRC, relation_name='"ANALYTICS"."PUBLIC"."stg_orders"'),
        _model("down", query, reads),
    ]
    tests = [*KEYS, _test(reads, "not_null", "id"), _test("model.shop.down", "not_null", "id")]
    down = _check(tmp_path, models, tests, nodes=nodes)["down"]
    assert down.refused is None, down.refused
    assert _statuses(down) == {"not_null(id)": "proved"}


def test_a_quoted_table_is_not_read_by_an_unquoted_name(tmp_path: Path) -> None:
    """Snowflake has no `STG_ORDERS` in this query."""
    sql = 'select stg_orders.id from "ANALYTICS"."PUBLIC"."stg_orders"'
    models = [
        _model("stg_orders", SELECT, SRC, relation_name='"ANALYTICS"."PUBLIC"."stg_orders"'),
        _model("down", sql, STG),
    ]
    assert _check(tmp_path, models)["down"].refused


def test_a_contracts_name_is_upper_case_unless_quoted(tmp_path: Path) -> None:
    sql = 'select id, amount as "amt" from RAW.PUBLIC.orders'
    contract: dict[str, Any] = {
        "id": "number(38,0)",
        "amt": {"data_type": "number(12,2)", "quote": True},
    }
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    [stg] = _check(tmp_path / "a", [_model("stg_orders", sql, SRC, contract=contract)]).values()
    assert stg.contract == []
    contract["amt"] = "number(12,2)"
    [stg] = _check(tmp_path / "b", [_model("stg_orders", sql, SRC, contract=contract)]).values()
    assert [i.column for i in stg.contract] == ["AMT", "amt"]


# -- contracts ----------------------------------------------------------------


def test_a_contract_with_the_models_types_is_met(tmp_path: Path) -> None:
    contract = {"id": "integer", "amount": "number(12,2)", "status": "varchar"}
    model = _model("stg_orders", SELECT, SRC, contract=contract)
    [stg] = _check(tmp_path, [model], [*KEYS, _test(STG, "unique", "id")]).values()
    assert (stg.contract, stg.notes) == ([], [])
    assert [t.skippable for t in stg.tests] == [True]


@pytest.mark.parametrize("on_model", [False, True], ids=["column", "model"])
@pytest.mark.parametrize("kind", ["not_null", "primary_key"])
def test_only_a_columns_not_null_is_trusted_to_stop_a_null(
    tmp_path: Path, kind: str, on_model: bool
) -> None:
    """dbt's `unique` passes NULLs by, so a reader has the key only where `id` can't be one
    (#6490)."""
    column: dict[str, Any] = {"data_type": "number(38,0)"}
    more: dict[str, Any] = {}
    if on_model:
        more["constraints"] = [{"type": kind, "columns": ["id"]}]
    else:
        column["constraints"] = [{"type": kind}]
    models = [
        _model("stg_orders", "select id from RAW.PUBLIC.orders", SRC, contract={"id": column})
        | more,
        _model("last", "select id from ANALYTICS.PUBLIC.stg_orders", STG),
    ]
    key = "dbt_utils.unique_combination_of_columns"
    tests = [
        _test(STG, "unique", "id"),
        _test("model.shop.last", key, None, combination_of_columns=["id"]),
    ]
    [status] = _statuses(_check(tmp_path, models, tests)["last"]).values()
    trusted = kind == "not_null" and not on_model
    assert status == ("proved" if trusted else "not_proved")


@pytest.mark.parametrize("declared", ["number", "number(38,2)", "number(10,2)", "variant"])
def test_a_contract_of_another_number_keeps_the_tests_in_dbt_build(
    tmp_path: Path, declared: str
) -> None:
    """dbt accepts it, and Snowflake converts the values when dbt creates the table:
    `amount > 0` holds of 0.4 and not of a 0 kept of it. So no reader assumes the test."""
    sql = "select amount from RAW.PUBLIC.orders where amount > 0"
    above = {"min_value": 0, "inclusive": False}
    warns = _test(STG, "dbt_utils.accepted_range", "amount", **above)
    warns["config"] = {"severity": "warn"}  # so that only its proof could make it hold
    res = _check(
        tmp_path,
        [
            _model("stg_orders", sql, SRC, contract={"amount": declared}),
            _model("down", "select amount from ANALYTICS.PUBLIC.stg_orders", STG),
        ],
        [warns, _test("model.shop.down", "dbt_utils.accepted_range", "amount", **above)],
    )
    stg, down = res["stg_orders"], res["down"]
    assert stg.contract == []
    [t] = stg.tests
    assert (t.status, t.skippable) == ("proved", False)
    compared, converted = stg.notes
    assert f"column AMOUNT: sverify does not compare the declared {declared} " in compared
    assert f"Snowflake converts AMOUNT to {declared}" in converted
    if declared == "variant":  # passed on, and a test of its value is not read
        [t] = down.tests
        assert down.types["AMOUNT"] == "variant" and t.status != "proved"
        return
    # The table's column has the declared type.
    want = {"number": "DECIMAL(38, 0)"}.get(declared, declared.upper().replace("NUMBER", "DECIMAL"))
    assert down.types["AMOUNT"].replace(" ", "") == want.replace(" ", "")
    assert [t.status for t in down.tests] == ["not_proved"]


def test_a_contracted_view_has_the_types_of_its_select(tmp_path: Path) -> None:
    contract = {"id": "number(10,0)", "amount": "number(12,2)", "status": "varchar"}
    model = _model("stg_orders", SELECT, SRC, contract=contract, materialized="view")
    [stg] = _check(tmp_path, [model], [*KEYS, _test(STG, "unique", "id")]).values()
    assert [t.skippable for t in stg.tests] == [True]


@pytest.mark.parametrize(
    ("declared", "met"),
    [
        *(("number(12,2)", True), ("decimal(12, 2)", True)),
        *(("number(38,2)", None), ("number(10,2)", None), ("number(12,1)", None)),
        *(("integer", None), ("variant", None)),
        *(("float", False), ("varchar", False), ("date", False)),
    ],
)
def test_a_contracts_type_beside_the_columns(declared: str, met: bool | None) -> None:
    """dbt refuses another kind of type. Of a number with other digits sverify can't tell
    yet what the table holds."""
    engine = adapters.engine("snowflake")
    assert engine.create("T", {"X": "number(12,2)"}, "no table") is None
    types = engine.plan("select x from T", ["T"])
    got = engine.contract_type(declared, "select x from T", "X", types["X"])
    assert (got.met, got.changes) == (met, met is not True)


@pytest.mark.parametrize(
    ("declared", "met"),
    [
        *(("varchar", True), ("text", True), ("string", True), ("char varying", True)),
        *(("char", None), ("character", None), ("nchar", None)),
        *(("char(1)", None), ("varchar(50)", None)),
    ],
)
def test_a_contracts_text_beside_a_varchar(declared: str, met: bool | None) -> None:
    """`CHAR` alone is `CHAR(1)`."""
    engine = adapters.engine("snowflake")
    assert engine.create("T", {"X": "varchar"}, "no table") is None
    types = engine.plan("select x from T", ["T"])
    got = engine.contract_type(declared, "select x from T", "X", types["X"])
    assert (got.met, got.changes) == (met, met is not True)


# -- the SQL of a test, and the session ---------------------------------------


@pytest.mark.parametrize(
    "test",
    [
        # A product of 13 digits after the point is rounded, and a text is converted to a number.
        _test(STG, "dbt_utils.expression_is_true", None, expression="amount * 0.12345678901 > 0"),
        _test(STG, "dbt_utils.expression_is_true", None, expression="status = 1"),
        _test(STG, "accepted_values", "id", values=["1", "2"]),
    ],
)
def test_a_condition_the_front_end_refuses_is_not_checked(tmp_path: Path, test: Any) -> None:
    [stg] = _check(tmp_path, [_model("stg_orders", SELECT, SRC)], [test]).values()
    [t] = stg.tests
    assert t.status == "not_checked"
    assert "sverify does not read it as Snowflake's SQL" in t.why


@pytest.mark.parametrize(
    ("sql", "changed"),
    [
        ("alter session set default_null_ordering = 'FIRST'", "DEFAULT_NULL_ORDERING"),
        ("alter session unset TIMESTAMP_TYPE_MAPPING", "TIMESTAMP_TYPE_MAPPING"),
        ("alter session set week_start = 7", "WEEK_START"),
        ("alter session set week_start = 0", None),
        ("alter schema s set default_ddl_collation = 'en-ci'", "DEFAULT_DDL_COLLATION"),
        ("alter session set timestamp_type_mapping = 'timestamp_ntz', query_tag = 'dbt'", None),
        ("grant usage on schema s to role r", None),
    ],
)
@pytest.mark.parametrize("place", ["on-run-start", "pre-hook"])
def test_a_hook_that_changes_an_assumed_parameter(
    tmp_path: Path, sql: str, changed: str | None, place: str
) -> None:
    model = _model("stg_orders", SELECT, SRC)
    nodes = {}
    if place == "pre-hook":
        model["config"]["pre-hook"] = [{"sql": sql}]
    else:
        nodes["operation.shop.shop-on-run-start-0"] = {
            "resource_type": "operation",
            "name": "shop-on-run-start-0",
            "raw_code": sql,
            "tags": [place],
        }
    [stg] = _check(tmp_path, [model], nodes=nodes).values()
    if changed is None:
        assert stg.refused is None
    else:
        assert f"the {place} of " in stg.refused and f"sets {changed}, and" in stg.refused


# -- an option Snowflake's profile leaves open ---------------------------------


def _open(model: Any, option: str = "case_mapping") -> None:
    """Every test is unproved for the open option, and the report names no error or source
    test that only the portable semantics has."""
    assert model.refused is None
    for t in model.tests:
        assert (t.status, t.reason, t.skippable) == ("not_proved", "profile_open", False), t.why
        assert option in t.why
        assert t.counterexample is None and not t.would_hold
    assert model.may_fail == [] and model.needed == []
    assert not model.deterministic


@pytest.mark.parametrize(
    ("sql", "column"),
    [
        ("select id, amount from RAW.PUBLIC.orders where lower(status) = 'a'", "amount"),
        ("select upper(status) as id, count(*) as n from RAW.PUBLIC.orders group by 1", "n"),
        (
            "select o.id, p.amount from RAW.PUBLIC.orders o join RAW.PUBLIC.orders p"
            " on upper(o.status) = lower(p.status)",
            "amount",
        ),
    ],
    ids=["filter", "group key", "join key"],
)
def test_upper_or_lower_that_picks_the_rows_leaves_every_test_unproved(
    tmp_path: Path, sql: str, column: str
) -> None:
    """Even where the source's values are plain letters, or the test reads neither function."""
    tests = [
        *KEYS,
        _test(SRC, "accepted_values", "status", values=["a", "b"]),
        _test(SRC, "not_null", "status"),
        _test(SRC, "not_null", "amount"),
        *(_test(STG, "not_null", c) for c in ("id", column)),
        _test(STG, "unique", "id"),
    ]
    [stg] = _check(tmp_path, [_model("stg_orders", sql, SRC)], tests, counterexamples=50).values()
    assert stg.tests
    _open(stg)
    assert not any("No proved test depends" in n for n in stg.notes)


@pytest.mark.parametrize("up", ["upper(status)", "lower(upper(status))"])
def test_upper_or_lower_as_an_output_leaves_the_other_columns_tests_proved(
    tmp_path: Path, up: str
) -> None:
    """#6507: each test has the checker's verdict on its own conditions under Snowflake's
    profile. A call that raises fails the statement, which stores no row (ruling 641 B1)."""
    tests = [
        *KEYS,
        _test(SRC, "accepted_values", "status", values=["a", "b"]),
        _test(SRC, "not_null", "status"),
        _test(STG, "not_null", "id"),
        _test(STG, "unique", "id"),
        _test(STG, "not_null", "up"),
        _test(STG, "accepted_values", "up", values=["A", "B"]),
    ]
    sql = f"select id, {up} as up from RAW.PUBLIC.orders"
    [stg] = _check(tmp_path, [_model("stg_orders", sql, SRC)], tests, counterexamples=50).values()
    on_id, on_up = stg.tests[:2], stg.tests[2:]
    assert [(t.status, t.skippable) for t in on_id] == [("proved", True)] * 2
    for t in on_up:
        assert (t.status, t.reason, t.skippable) == ("not_proved", "profile_open", False)
        assert "case_mapping" in t.why and t.counterexample is None and not t.would_hold
    [note] = [n for n in stg.notes if "No proved test depends" in n]
    assert "case_mapping" in note and "the model's build fails" in note
    assert stg.may_fail == [] and stg.needed == [] and not stg.deterministic


def test_the_tests_have_the_checkers_verdicts(tmp_path: Path) -> None:
    """sverify-dbt adds no rule of its own for an option that reaches the whole plan: a
    `DISTINCT` of a double leaves every test unproved, by the checker's rows alone."""
    import sverify as sv

    yaml = {"id": "number(9,0)", "f": "float", "status": "text"}
    tests = [*KEYS, *(_test(STG, k, "id") for k in ("not_null", "unique"))]
    for i, (sql, proved) in enumerate(
        (
            ("select distinct f, id from RAW.PUBLIC.orders", False),
            ("select f, id from RAW.PUBLIC.orders where f = f", False),
            ("select f, id, upper(status) as up from RAW.PUBLIC.orders", True),
        )
    ):
        root = tmp_path / str(i)
        root.mkdir()
        [stg] = _check(
            root, [_model("stg_orders", sql, SRC)], tests, yaml=yaml, catalog=None
        ).values()
        r = sv.verify(
            sql.replace("RAW.PUBLIC.orders", "orders"),
            tables={"orders": {"id": "decimal(9,0)", "f": "double", "status": "varchar"}},
            requires={"orders": ["id is not null", sv.unique("id")]},
            ensures=["id is not null", sv.unique("id")],
            dialect="snowflake",
            semantics="snowflake",
            counterexamples=0,
        )
        assert r.meaning is not None and r.meaning.open and all(c.portable for c in r.ensures)
        rows = [c.meaning is not None and c.meaning.proved for c in r.ensures]
        assert rows == [t.status == "proved" for t in stg.tests] == [proved] * 2


def test_a_source_test_the_model_needs_is_named_beside_an_open_option(tmp_path: Path) -> None:
    """A test no open option reaches still waits for the source tests without which the
    model may fail."""
    sql = "select id, amount + 1 as more, upper(status) as up from RAW.PUBLIC.orders"
    tests = [*KEYS, _test(STG, "not_null", "id"), _test(STG, "unique", "id")]
    yaml = {**YAML, "status": "text", "amount": "number(38,0)"}
    [stg] = _check(
        tmp_path, [_model("stg_orders", sql, SRC)], tests, yaml=yaml, catalog=None
    ).values()
    assert stg.refused is None and stg.needed
    assert [t.status for t in stg.tests] == ["not_proved"] * 2


def test_a_sum_that_may_overflow_keeps_the_tests_of_its_key(tmp_path: Path) -> None:
    """Snowflake's profile leaves open what happens where the `SUM` doesn't fit its type.
    That reaches the sum's tests, not the key's."""
    sql = "select id, sum(amount) as total from RAW.PUBLIC.orders group by id"
    on = [(STG, "not_null", "id"), (STG, "unique", "id"), (STG, "not_null", "total")]
    tests = [*KEYS, _test(SRC, "not_null", "amount"), *(_test(*t) for t in on)]
    yaml = {**YAML, "status": "text", "amount": "number(38,0)"}
    [stg] = _check(
        tmp_path, [_model("stg_orders", sql, SRC)], tests, yaml=yaml, catalog=None
    ).values()
    assert stg.refused is None
    assert [(t.status, t.skippable) for t in stg.tests[:2]] == [("proved", True)] * 2
    assert (stg.tests[2].reason, stg.tests[2].skippable) == ("profile_open", False)


def test_a_surrogate_keys_model_is_read_and_its_hash_is_never_proved_unique(tmp_path: Path) -> None:
    """The SQL `dbt_utils.generate_surrogate_key` compiles to."""
    sql = (
        "select md5(cast(coalesce(cast(id as TEXT), '_dbt_utils_surrogate_key_null_') || '-' ||"
        " coalesce(cast(status as TEXT), '_dbt_utils_surrogate_key_null_') as TEXT)) as sk, id"
        " from RAW.PUBLIC.orders where status is null or status not like 'test%'"
    )
    tests = [*KEYS, *(_test(STG, t, c) for c in ("sk", "id") for t in ("not_null", "unique"))]
    [stg] = _check(tmp_path, [_model("stg_orders", sql, SRC)], tests).values()
    assert stg.refused is None
    assert {t.name: t.skippable for t in stg.tests} == {
        "not_null_sk": True,
        "unique_sk": False,
        "not_null_id": True,
        "unique_id": True,
    }


def test_substr_as_an_output_leaves_only_its_own_tests_unproved(tmp_path: Path) -> None:
    sql = "select id, substr(status, 1, 2) as s from RAW.PUBLIC.orders"
    tests = [
        *KEYS,
        _test(SRC, "not_null", "status"),
        _test(STG, "unique", "id"),
        _test(STG, "not_null", "s"),
    ]
    [stg] = _check(tmp_path, [_model("stg_orders", sql, SRC)], tests).values()
    on_id, on_s = stg.tests
    assert stg.refused is None and (on_id.status, on_id.skippable) == ("proved", True)
    assert (on_s.status, on_s.reason, on_s.skippable) == ("not_proved", "profile_open", False)
    assert "substring_range" in on_s.why


def test_a_reader_of_a_model_with_upper_is_proved_from_its_tests(tmp_path: Path) -> None:
    down = "model.shop.down"
    res = _check(
        tmp_path,
        [
            _model("stg_orders", "select id, upper(status) as up from RAW.PUBLIC.orders", SRC),
            _model("down", "select id, up from ANALYTICS.PUBLIC.stg_orders", STG),
        ],
        [
            *(_test(on, kind, "id") for on in (STG, down) for kind in ("not_null", "unique")),
            *(_test(on, "accepted_values", "up", values=["A", "B"]) for on in (STG, down)),
            _test(down, "not_null", "up"),
        ],
    )
    assert res["down"].types == {"ID": "DECIMAL(38, 0)", "UP": "VARCHAR"}
    assert {t.label.split("(")[0]: t.status for t in res["down"].tests} == {
        "not_null": "not_proved",  # of `up`: nothing upstream tests it
        "unique": "proved",
        "accepted_values": "proved",
    }
    assert [t.status for t in res["down"].tests if t.label == "not_null(id)"] == ["proved"]
    assert {t.reason for t in res["stg_orders"].tests} == {"profile_open"}


# -- the reference page -------------------------------------------------------

PAGE = Path(__file__).parents[3] / "docs" / "dbt-reference.md"


@pytest.mark.skipif(not PAGE.is_file(), reason="needs the repository's docs")
def test_the_documented_query_prints_yaml_that_is_read(tmp_path: Path) -> None:
    """On DuckDB, whose information_schema has the same columns; the two filters that name
    Snowflake's schema and type are DuckDB's here."""
    import duckdb
    import yaml

    match = re.search(r"```sql\n(SELECT.*?)```", PAGE.read_text(encoding="utf-8"), re.DOTALL)
    assert match is not None
    query = match[1]
    for snowflake, duck in [
        ("'PUBLIC'", "'main'"),
        ("'ORDERS'", "'orders'"),
        ("data_type = 'NUMBER'", "data_type LIKE 'DECIMAL%'"),
    ]:
        assert snowflake in query
        query = query.replace(snowflake, duck)
    con = duckdb.connect()
    con.execute("CREATE TABLE orders (id DECIMAL(38, 0), status VARCHAR, amount DECIMAL(12, 2))")
    printed = "\n".join(row[0] for row in con.execute(query).fetchall())
    columns = {c["name"]: c["data_type"] for c in yaml.safe_load(printed)}
    assert columns == {"id": "number(38,0)", "amount": "number(12,2)"}
    [stg] = _check(tmp_path, [_model("stg_orders", SELECT, SRC)], yaml=columns).values()
    assert stg.types["AMOUNT"] == "DECIMAL(12, 2)"


# -- the clock ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("price", "proved"),
    [
        ("amount / 100", [True, True]),
        ("greatest(amount, 0)", [True, True]),
        ("amount / nullif(quantity, 0)", [True, False]),
        # Nothing says that quantity isn't 0, where Snowflake raises.
        ("amount / quantity", [False, False]),
    ],
)
def test_the_tests_of_a_model_with_a_quotient(
    tmp_path: Path, price: str, proved: list[bool]
) -> None:
    yaml = {**YAML, "status": "text", "quantity": "number(9,0)"}
    tests = [
        *KEYS,
        _test(SRC, "not_null", "amount"),
        _test(STG, "unique", "id"),
        _test(STG, "not_null", "price"),
    ]
    models = [_model("stg_orders", f"select id, {price} as price from RAW.PUBLIC.orders", SRC)]
    [stg] = _check(tmp_path, models, tests, yaml=yaml, catalog=None).values()
    assert [t.skippable for t in stg.tests] == proved


def test_a_model_by_month_keeps_its_key(tmp_path: Path) -> None:
    """A month's `DATE_TRUNC` groups the rows, so it is a key and not NULL."""
    sql = (
        "select date_trunc('month', day) as month, count(*) as n from RAW.PUBLIC.orders"
        " where day is not null and datediff(day, '2020-01-01'::date, day) >= 0 group by 1"
    )
    tests = [_test(STG, "unique", "month"), _test(STG, "not_null", "month")]
    [stg] = _check(
        tmp_path, [_model("stg_orders", sql, SRC)], tests, yaml={"day": "date"}, catalog=None
    ).values()
    assert [t.skippable for t in stg.tests] == [True, True]


@pytest.mark.parametrize("catalog", [None, {**CATALOG, "PLACED_AT": "TIMESTAMP_NTZ"}])
@pytest.mark.parametrize("declared", ["timestamp_ntz(6)", "timestamp_ntz"])
def test_a_day_of_a_timestamp_needs_its_precision_in_the_yaml(
    tmp_path: Path, declared: str, catalog: dict[str, str] | None
) -> None:
    """The catalog lists every precision as TIMESTAMP_NTZ, so the YAML's counts beside it."""
    sql = "select id, date_trunc('day', placed_at) as day from RAW.PUBLIC.orders"
    yaml = {**YAML, "status": "text", "placed_at": declared}
    tests = [*KEYS, _test(STG, "unique", "id")]
    models = [_model("stg_orders", sql, SRC)]
    [stg] = _check(tmp_path, models, tests, yaml=yaml, catalog=catalog).values()
    if declared.endswith("(6)"):
        assert stg.refused is None and [t.status for t in stg.tests] == ["proved"]
    else:
        assert "has nanoseconds" in stg.refused


@pytest.mark.parametrize(
    ("sql", "tests", "proved"),
    [
        (
            "select id, rank() over (partition by status order by amount desc) as r,"
            " count(*) over (partition by status) as n from RAW.PUBLIC.orders",
            [("unique", "id"), ("not_null", "r"), ("not_null", "n")],
            [True, True, True],
        ),
        (
            "select id, status from RAW.PUBLIC.orders"
            " qualify dense_rank() over (partition by status order by id) = 1",
            [("unique", "id"), ("not_null", "id"), ("not_null", "status")],
            [True, True, False],
        ),
    ],
)
def test_the_tests_of_a_model_with_a_window(
    tmp_path: Path, sql: str, tests: list[tuple[str, str]], proved: list[bool]
) -> None:
    listed = [*KEYS, *(_test(STG, kind, column) for kind, column in tests)]
    [stg] = _check(tmp_path, [_model("stg_orders", sql, SRC)], listed).values()
    assert [t.skippable for t in stg.tests] == proved


RUNNING = (
    "select id, sum(amount) over (partition by status order by id"
    " rows between unbounded preceding and current row) as total from RAW.PUBLIC.orders"
)


@pytest.mark.parametrize(
    ("sql", "statuses"),
    [
        # `amount` may be NULL, and so may a sum of it.
        (RUNNING, [("proved", True), ("not_proved", False)]),
        (
            f"select id, total from ({RUNNING}) t where total > 0",
            [("proved", False), ("proved", False)],
        ),
        (
            f"select id, rank() over (order by total) as total from ({RUNNING}) t",
            [("proved", True), ("proved", False)],
        ),
    ],
)
def test_dbt_runs_the_tests_that_depend_on_a_sum_over_a_window(
    tmp_path: Path, sql: str, statuses: list[tuple[str, bool]]
) -> None:
    """Without bounds on the source, such a sum may pass its digits. The proof assumes that it
    doesn't, as it does for a group's sum (#6960), and dbt checks no assumption, so it runs the
    tests."""
    tests = [*KEYS, _test(STG, "unique", "id"), _test(STG, "not_null", "total")]
    [stg] = _check(tmp_path, [_model("stg_orders", sql, SRC)], tests).values()
    assert [(t.status, t.skippable) for t in stg.tests] == statuses
    assert all(t.reason == "may_be_false" for t in stg.tests if t.status == "not_proved")


def test_a_sum_over_a_window_with_ties_leaves_its_tests_open(tmp_path: Path) -> None:
    """Rows with one `placed_at` have no order of their own, so the check's frames may not be
    the result's, and it covers no such sum (ruling 692)."""
    ties = RUNNING.replace("order by id", "order by placed_at")
    sql = f"select id, total from ({ties}) t where total > 0"
    tests = [*KEYS, _test(STG, "unique", "id"), _test(STG, "not_null", "total")]
    [stg] = _check(tmp_path, [_model("stg_orders", sql, SRC)], tests).values()
    for t in stg.tests:
        assert (t.status, t.skippable, t.reason) == ("not_proved", False, "profile_open"), t
        assert "overflow" in t.why


FILTERED = f"select id, total from ({RUNNING}) t where total > 0"


@pytest.mark.parametrize(
    ("sql", "digits", "given", "proved"),
    [
        (RUNNING, "number(18,0)", "range", {"unique", "not_null(id)"}),
        (RUNNING, "number(18,0)", "rows", {"unique", "not_null(id)"}),
        (
            RUNNING,
            "number(18,0)",
            "range rows",
            {"unique", "not_null(id)", "range", "not_null(total)"},
        ),
        (FILTERED, "number(18,0)", "range", set()),
        (FILTERED, "number(18,0)", "rows", set()),
        (
            FILTERED,
            "number(18,0)",
            "range rows",
            {"unique", "not_null(id)", "range", "not_null(total)"},
        ),
        # So few digits that the row count alone keeps the sum within 38.
        (FILTERED, "number(12,2)", "rows", {"unique", "not_null(id)", "not_null(total)"}),
    ],
)
def test_a_range_and_a_row_count_bound_a_sum_over_a_window(
    tmp_path: Path, sql: str, digits: str, given: str, proved: set[str]
) -> None:
    """#6826, and #7002: the running sum itself is not NULL, as each row is in its own frame."""
    ranged, counted = (
        "dbt_utils.accepted_range",
        "dbt_expectations.expect_table_row_count_to_be_between",
    )
    bounds = {
        "range": _test(SRC, ranged, "amount", min_value=0, max_value=10**6),
        "rows": _test(SRC, counted, min_value=0, max_value=10**6),
    }
    asked = {
        "unique": _test(STG, "unique", "id"),
        "not_null(id)": _test(STG, "not_null", "id"),
        "range": _test(STG, ranged, "total", min_value=0, max_value=10**12),
        "not_null(total)": _test(STG, "not_null", "total"),
    }
    tests = [*KEYS, _test(SRC, "not_null", "amount"), *(bounds[b] for b in given.split())]
    yaml = {**YAML, "amount": digits}
    model = _model("stg_orders", sql, SRC)
    [stg] = _check(tmp_path, [model], [*tests, *asked.values()], yaml=yaml).values()
    assert {k for k, t in zip(asked, stg.tests, strict=True) if t.skippable} == proved


def test_a_load_stamp_keeps_a_models_tests(tmp_path: Path) -> None:
    """The stamp reaches the model's readers through each `select *` (ruling 632)."""
    stamped = (
        "with renamed as (select id, amount, current_timestamp() as _loaded_at "
        "from RAW.PUBLIC.orders) select * from renamed"
    )
    down = "model.shop.down"
    res = _check(
        tmp_path,
        [
            _model("stg_orders", stamped, SRC),
            _model("down", "select * from ANALYTICS.PUBLIC.stg_orders", STG),
        ],
        [
            *KEYS,
            *(_test(on, kind, "id") for on in (STG, down) for kind in ("not_null", "unique")),
            *(_test(on, "not_null", "_loaded_at") for on in (STG, down)),
        ],
    )
    for model in res.values():
        assert model.refused is None
        assert _statuses(model) == {
            "not_null(id)": "proved",
            "unique(id)": "proved",
            "not_null(_loaded_at)": "proved",
        }


def test_a_filter_on_the_clock_is_refused_with_a_form_snowflake_reads(tmp_path: Path) -> None:
    sql = "select id from RAW.PUBLIC.orders where placed_at < current_timestamp()"
    [stg] = _check(tmp_path, [_model("stg_orders", sql, SRC)]).values()
    assert "CURRENT_TIMESTAMP() is not read here" in stg.refused
    assert "'{{ run_started_at.date() }}'::date" in stg.refused
    assert "timestamptz" not in stg.refused  # the front-end refuses it


# -- what a refusal tells (#6915) -----------------------------------------------

WIDE = {"id": "number(38,0)", "status": "varchar", "doc": "variant", "placed": "date"}


def _refused(root: Path, sql: str, types: dict[str, str] = WIDE, **kw: Any) -> Any:
    return _check(root, [_model("m", sql, SRC, **kw)], yaml=types, catalog=None)["m"]


def test_a_refused_model_lists_every_reason(tmp_path: Path) -> None:
    m = _refused(
        tmp_path,
        "with src as (select * from RAW.PUBLIC.orders) select to_varchar(id) as t, doc:colour as c,"
        " trim(split_part(status, '-', 1)) as p, placed::varchar as d from src"
        " where split_part(status, '-', 1) = 'a'",
    )
    shown = [
        "TO_VARCHAR(id) is",
        "doc:colour is",
        "SPLIT_PART(status, '-', 1) is",
        "AS VARCHAR) gives string from date",
    ]
    assert len(m.blockers) == 4 and m.blockers[0] == m.refused
    assert all(sum(s in why for why in m.blockers) == 1 for s in shown)
    assert not any("Ibis" in why for why in m.blockers)


def test_a_column_that_only_a_star_reads_is_a_reason_too(tmp_path: Path) -> None:
    m = _refused(
        tmp_path,
        "with src as (select * from RAW.PUBLIC.orders) select * from src"
        " where split_part(status, '-', 1) = 'a'",
        WIDE | {"place": "geography"},
    )
    assert ["SPLIT_PART" in m.blockers[0], "the column PLACE of" in m.blockers[1]] == [True, True]
    assert len(m.blockers) == 2


_K = "with c as (select id, regexp_substr(status, 'a+') as k from RAW.PUBLIC.orders) "


@pytest.mark.parametrize(
    ("sql", "shown"),
    [
        # `||` with a date is refused for a NULL too.
        ("select split_part(status, '-', 1) || placed as a from t", ["SPLIT_PART"]),
        # What a NULL breaks: an aggregate, an order, a window without its function.
        ("select id, sum(regexp_substr(status, 'a+')) as n from t group by id", ["REGEXP_SUBSTR"]),
        ("select sum(regexp_substr(status, 'a+')) over (order by id) as n from t", ["REGEXP_S"]),
        ("select max(hash(id)) as n from t", ["HASH(id)"]),
        ("select id from t order by regexp_substr(status, 'a+')", ["REGEXP_SUBSTR"]),
        ("select id, ntile(4) over (order by id) as q from t", ["NTILE(4)"]),
        ("select id from t qualify ntile(4) over (order by id) = 1", ["NTILE(4)"]),
        # The same through a column.
        (_K + "select sum(k) as n from c", ["REGEXP_SUBSTR"]),
        (_K + "select id from c order by k", ["REGEXP_SUBSTR"]),
        (_K + "select k + 1 as n from c", ["REGEXP_SUBSTR"]),
        (_K + "select -k as n from c", ["REGEXP_SUBSTR"]),
        (_K + "select round(k, 1) as n from c", ["REGEXP_SUBSTR"]),
        (_K + "select year(k) as n from c", ["REGEXP_SUBSTR"]),
        ("select z + 1 as n from (select hash(id) from t) as c(z)", ["HASH(id)"]),
        (
            "select k + 1 as n from (select id as k from t union all select hash(id) from t)",
            ["HASH(id)"],
        ),
        # What the query has besides is found behind them.
        (
            "select id, sum(regexp_substr(status, 'a+')) as n, sha1(status) as h from t"
            " group by id, status having max(hash(id)) > 1",
            ["REGEXP_SUBSTR", "SHA1(status)", "HASH(id)"],
        ),
        (
            "select ntile(4) over (order by id) as a, ratio_to_report(id) over () as b from t",
            ["NTILE(4)", "RATIO_TO_REPORT(id)"],
        ),
        (_K + "select sha1(k) as n, sum(k) as s from c group by k", ["SHA1(k)", "REGEXP_SUBSTR"]),
        (
            "select hash(status) as status, sha1(status) as h from t",
            ["HASH(status)", "SHA1(orders.status)"],
        ),
    ],
)
def test_the_reasons_are_the_querys_own(tmp_path: Path, sql: str, shown: list[str]) -> None:
    """A NULL that the search writes causes refusals that the model's SQL doesn't have."""
    m = _refused(tmp_path, sql.replace("from t", "from RAW.PUBLIC.orders"))
    assert len(m.blockers) == len(shown), m.blockers
    for s in shown:
        assert sum(s in why for why in m.blockers) == 1, m.blockers


def test_an_inherited_refusal_names_the_model_where_it_starts(tmp_path: Path) -> None:
    read = "select t from ANALYTICS.PUBLIC."
    models = _check(
        tmp_path,
        [
            _model("a", "select to_varchar(id) as t from RAW.PUBLIC.orders", SRC),
            _model("b", read + "a", "model.shop.a"),
            _model("c", read + "b", "model.shop.b"),
            _model("d", read + "c", "model.shop.c"),
        ],
        yaml=WIDE,
        catalog=None,
    )
    assert [m.cause for m in models.values()] == [None, *["model.shop.a"] * 3]
    why = models["a"].refused
    assert models["b"].refused.startswith(f"ref('a') could not be read ({why}), ")
    through = f"ref('c') could not be read, as it depends on ref('a') ({why}), "
    assert models["d"].refused.startswith(through)


@pytest.mark.parametrize("materialized", ["table", "incremental"])
def test_a_model_that_reads_its_own_table(tmp_path: Path, materialized: str) -> None:
    m = _refused(
        tmp_path,
        "select id from RAW.PUBLIC.orders where id > (select max(id) from ANALYTICS.PUBLIC.m)",
        materialized=materialized,
    )
    assert "its rows depend on those of the run before" in m.refused
    assert ("--full-refresh" in m.refused) is (materialized == "incremental")


def test_a_test_with_an_unclear_comparison_stays_with_dbt(tmp_path: Path) -> None:
    """`flag = other is null` is proved in one reading and fails in the other, and
    Snowflake doesn't say which it has: neither the test nor a `where` is read (#6920)."""
    expression = "dbt_utils.expression_is_true"
    unclear = "flag = other is null"
    res = _check(
        tmp_path,
        [
            _model(
                "stg_orders",
                "select id, false as flag, false as other from RAW.PUBLIC.orders",
                SRC,
            )
        ],
        [
            _test(STG, expression, None, expression=unclear),
            _test(STG, expression, None, expression="id <> id")
            | {"config": {"where": "flag <> other is null and flag"}},
            _test(STG, expression, None, expression="flag = (other is null)"),
        ],
    )
    tests = res["stg_orders"].tests
    assert [t.status for t in tests] == ["not_checked", "not_checked", "proved"]
    for t in tests[:2]:
        assert "beside each other without parentheses" in str(t)


def test_a_bound_that_is_unclear_beside_its_column_stays_with_dbt(tmp_path: Path) -> None:
    """dbt writes `n >= m is null` for the bound `m is null` (#6928)."""
    ranged = "dbt_utils.accepted_range"
    res = _check(
        tmp_path,
        [_model("stg_orders", "select id, 0 as n, 1 as m from RAW.PUBLIC.orders", SRC)],
        [
            _test(STG, ranged, "n", min_value="m is null"),
            _test(STG, ranged, "n", max_value="m"),
            _test(STG, ranged, "n", min_value=0),
        ],
    )
    tests = res["stg_orders"].tests
    assert [t.status for t in tests] == ["not_checked", "proved", "proved"]


# -- the readers of a refused model (ruling 640) ------------------------------

NOTE = "which sverify could not read. The proofs assume the column types"


def _past(root: Path, *, select: str = "id, amount", catalog: Any = None, **packed: Any) -> Any:
    """`labels`, which reads `packed`, a model with a function that isn't read, and has a
    `not_null` test. `packed` has the columns `catalog` in the catalog."""
    sql = "select peel(id) as id, amount from RAW.PUBLIC.orders"
    models = [
        _model("packed", sql, SRC, **packed),
        _model("labels", f"select {select} from ANALYTICS.PUBLIC.packed", "model.shop.packed"),
    ]
    tests = [_test(f"model.shop.{m['name']}", "not_null", "id") for m in models]
    got = _check(root, models, tests, listed={"packed": catalog} if catalog else {})
    assert got["packed"].refused
    return got["labels"]


def _skips(model: Any) -> list[tuple[str, bool]]:
    return [(t.status, t.skippable) for t in model.tests]


FULL = {"id": "number(38,0)", "amount": "number(12,2)"}


def test_a_contract_on_a_refused_table_lets_its_reader_skip(tmp_path: Path) -> None:
    labels = _past(tmp_path, contract=FULL)
    assert _skips(labels) == [("proved", True)]
    assert not any(NOTE in n for n in labels.notes)


@pytest.mark.parametrize(
    ("types", "place"),
    [
        ({"catalog": {c.upper(): t for c, t in FULL.items()}}, "target/catalog.json"),
        ({"columns": _columns(FULL)}, "its YAML"),
    ],
)
def test_the_reader_of_a_refused_model_has_its_stated_types(
    tmp_path: Path, types: dict[str, Any], place: str
) -> None:
    labels = _past(tmp_path, **types)
    assert _skips(labels) == [("proved", False)]
    (note,) = [n for n in labels.notes if NOTE in n]
    assert place in note and "An enforced contract on ref('packed'), materialized as" in note


def test_a_contract_with_a_bare_number_names_the_column(tmp_path: Path) -> None:
    labels = _past(tmp_path, select="id", contract=FULL | {"amount": "number"})
    assert _skips(labels) == [("proved", False)]
    (note,) = [n for n in labels.notes if NOTE in n]
    assert "The contract of ref('packed') removes this once its YAML gives the full type" in note
    assert "of AMOUNT, a number's with its precision and scale" in note
    assert "An enforced contract" not in note


def test_a_bare_number_of_a_refused_model_stops_only_the_reader_that_uses_it(
    tmp_path: Path,
) -> None:
    for name, select in (("a", "id, amount"), ("b", "id")):
        (tmp_path / name).mkdir()
        listed = {"ID": "NUMBER(38,0)", "AMOUNT": "NUMBER"}
        labels = _past(tmp_path / name, select=select, catalog=listed)
        if name == "a":
            assert "it uses AMOUNT of ref('packed')" in labels.refused
        else:
            assert _skips(labels) == [("proved", False)]


def test_a_refused_models_timestamp_has_the_yamls_precision(tmp_path: Path) -> None:
    labels = _past(
        tmp_path,
        select="id, placed_at",
        columns=_columns({"id": "number(38,0)", "placed_at": "timestamp_ntz(6)"}),
        catalog={"ID": "NUMBER(38,0)", "PLACED_AT": "TIMESTAMP_NTZ"},
    )
    assert _skips(labels) == [("proved", False)]
    assert any("placed_at of ref('packed') has no digits finer" in n for n in labels.notes)


# -- a column written with its schema ------------------------------------------


@pytest.mark.parametrize(
    ("select", "status"),
    [
        (
            "select (select max(RAW.PUBLIC.orders.id + RAW.OLD.orders.id) from RAW.OLD.orders) as v"
            " from RAW.PUBLIC.orders",
            ("not_checked", False),
        ),
        (
            "select (select max(o.id) from RAW.OLD.orders as o) as v from RAW.PUBLIC.orders as c",
            ("proved", True),
        ),
    ],
    ids=["full names", "aliases"],
)
def test_a_column_written_through_ref_is_not_read_from_another_schema(
    tmp_path: Path, select: str, status: tuple[str, bool]
) -> None:
    """`{{ source('raw', 'orders') }}.id` was read from the `orders` of the other schema, whose
    test proved the model's, and `dbt build` left that out, though it fails at a negative id
    (#7036)."""
    old = _model("old_orders", SELECT, SRC, relation_name="RAW.OLD.orders")
    m = _check(
        tmp_path,
        [old, _model("m", select, SRC, "model.shop.old_orders")],
        [
            _test("model.shop.old_orders", "dbt_utils.accepted_range", "id", min_value=0),
            _test("model.shop.m", "dbt_utils.accepted_range", "v", min_value=0),
        ],
        yaml=YAML | {"id": "number(9,0)"},
    )["m"]
    [t] = m.tests
    assert (t.status, t.skippable) == status, m.refused
    assert ("cannot tell which table" in (m.refused or "")) == (status[0] == "not_checked")
