"""A list function over nothing but typed `NULL`s keeps their type on DuckDB (#6775). A value read
out of the list takes the type beside it, so text beside a number would be read as one."""

import datetime

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.errors import UnsupportedError

ROWS = pa.table({"id": pa.array([1, 2], pa.int64())})
# Of each type: a constant, its value and what DuckDB calls the type.
TYPES = {
    "VARCHAR": ("'007'", "007", pa.string()),
    "BOOLEAN": ("true", True, pa.bool_()),
    "DATE": ("DATE '2024-05-06'", datetime.date(2024, 5, 6), pa.date32()),
}
# `{n}` is a typed `NULL` and `{l}` a typed `NULL` list, with DuckDB's value.
LISTS: dict[str, list] = {
    "list_prepend({n}, {l})": [None],
    "list_prepend(NULL, {l})": [None],
    "list_prepend({n}, [{n}])": [None, None],
    "list_append({l}, {n})": [None],
    "list_concat([{n}], {l})": [None],
    "list_concat({l}, [{n}])": [None],
    "list_concat({l}, {l})": [],
    "list_prepend({n}, list_concat({l}, {l}))": [None],
    "flatten([[{n}]])": [None],
    "flatten([{l}, [{n}]])": [None],
}
STEPS = {
    "column": "SELECT id, {x} AS x FROM t",
    "key": "SELECT {x} AS x, count(*) AS n FROM t GROUP BY 1",
    "aggregate": "SELECT id, any_value({x}) AS x FROM t GROUP BY id",
    "distinct": "SELECT DISTINCT {x} AS x FROM t",
}


@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("ty", TYPES)
def test_a_list_function_of_nulls_keeps_their_type(ty: str, step: str) -> None:
    constant, value, arrow = TYPES[ty]
    con = sv.connect(engine="duckdb")
    con.put("t", ROWS)
    for form, want in LISTS.items():
        x = form.format(n=f"NULL::{ty}", l=f"NULL::{ty}[]")
        query = f"SELECT coalesce(x[1], {constant}) AS o, x FROM ({STEPS[step].format(x=x)}) q"
        got = sv.verify(query, tables={"t": ROWS.schema}).run(con, "duckdb")
        assert got.schema.field("o").type == arrow, query
        assert set(got["o"].to_pylist()) == {value}, query
        assert all(v == want for v in got["x"].to_pylist()), query
        assert got.schema.field("x").type.value_type == arrow, query


@pytest.mark.parametrize("ty", TYPES)
def test_a_list_of_nulls_runs_where_nothing_gives_its_type(ty: str) -> None:
    null, no_list = f"NULL::{ty}", f"NULL::{ty}[]"
    con = sv.connect(engine="duckdb")
    con.put("t", ROWS)
    # The list, whether it's NULL, and its length.
    lists = {x.format(n=null, l=no_list): (False, len(want)) for x, want in LISTS.items()} | {
        no_list: (True, None),
        f"[{null}]": (False, 1),
        f"flatten({no_list}[])": (True, None),
        f"flatten([{no_list}])": (False, 0),
        f"({no_list}[])[1]": (True, None),
        f"[{no_list}][1]": (True, None),
        f"([({no_list}[])[1], [NULL, {null}]])[2]": (False, 2),
        f"([([{no_list}, {no_list}])[2], [NULL, {null}]])[2]": (False, 2),
    }
    for x, (is_null, length) in lists.items():
        distinct = f"{x} IS DISTINCT FROM [{TYPES[ty][0]}]"
        query = f"SELECT {x} IS NULL AS o, len({x}) AS n, {distinct} AS d FROM t"
        got = sv.verify(query, tables={"t": ROWS.schema}).run(con, "duckdb")
        assert got.to_pylist() == [{"o": is_null, "n": length, "d": True}] * 2, query


@pytest.mark.parametrize("ty", ["string", "boolean", "date"])
def test_a_lambda_over_nulls_alone_is_refused(ty: str) -> None:
    """Its result would lose the type: Polars gave a list of integers."""
    t = ibis.table({"id": "int64"}, name="t")
    null = ibis.literal(None, type=ty)
    one = ibis.array([null])
    for x in (
        one.map(lambda e: e),
        one.filter(lambda e: e.isnull()),
        ibis.array([t.id]).map(lambda _: null),
    ):
        with pytest.raises(UnsupportedError, match="read it from a NULL"):
            sv.verify(t.select(o=x))


def test_a_list_of_nulls_beside_a_typed_one_has_its_type() -> None:
    """The first branch of a `CASE` gave the type, though it held only `NULL`s."""
    t = ibis.table({"id": "int64", "l": "array<string>"}, name="t")
    nulls = ibis.array([ibis.literal(None, type="string")])
    for x in (ibis.ifelse(t.id > 1, nulls, t.l), ibis.coalesce(nulls, t.l)):
        assert isinstance(x, ibis.expr.types.ArrayValue)
        report = sv.verify(t.select(o=x.map(lambda e: e)))
        assert report.verdict is sv.Verdict.PROVED
        assert report.output["o"].value_type.is_string()


def test_a_literal_list_that_starts_with_null_has_its_other_elements_type() -> None:
    con = sv.connect(engine="polars")
    con.put("t", ROWS.append_column("l", pa.array([["a"], None])))
    t = ibis.table({"id": "int64", "l": "array<string>"}, name="t")
    literal = ibis.literal([None, "x"], type="array<string>")
    assert isinstance(literal, ibis.expr.types.ArrayValue)
    for x, want in (
        (literal.map(lambda e: e), [[None, "x"]] * 2),
        (t.l.map(lambda _: literal), [[[None, "x"]], None]),
    ):
        got = sv.verify(t.select(o=x)).run(con, "polars", unverified=True)["o"]
        assert got.to_pylist() == want


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_case_of_a_literal_list_and_nulls_has_the_literals_type(engine: str) -> None:
    con = sv.connect(engine=engine)
    con.put("t", ROWS)
    case = "CASE WHEN id = 1 THEN {} WHEN id = 2 THEN [NULL::{}] END"
    for ty, (constant, value, arrow) in TYPES.items():
        for literal, want in (
            (f"[{constant}, NULL]", [value, None]),
            (f"[NULL, {constant}]", [None, value]),
        ):
            x = case.format(literal, ty)
            query = f"SELECT {x} AS o, {x} IS DISTINCT FROM {literal} AS d FROM t ORDER BY id"
            got = sv.verify(query, tables={"t": ROWS.schema}).run(con, engine)
            assert got["o"].to_pylist() == [want, [None]], query
            assert got["d"].to_pylist() == [False, True], query
            element = got.schema.field("o").type.value_type
            assert element == arrow or pa.types.is_large_string(element) and ty == "VARCHAR", query


def test_a_list_of_nulls_compares_with_a_typed_list() -> None:
    con = sv.connect(engine="duckdb")
    con.put("t", ROWS)
    nulls = "CASE WHEN id > 1 THEN [NULL::BIGINT] ELSE NULL::BIGINT[] END"
    query = (
        f"SELECT flatten([[NULL::BIGINT, id], [NULL::BIGINT]]) = {nulls} AS o FROM t ORDER BY id"
    )
    got = sv.verify(query, tables={"t": ROWS.schema}).run(con, "duckdb")
    assert got["o"].to_pylist() == [None, False]
    with pytest.raises(UnsupportedError, match="equal of array<int64>, int64"):
        sv.verify("SELECT [NULL::BIGINT] = id AS o FROM t", tables={"t": ROWS.schema})


def test_a_lambda_over_a_null_integer_runs() -> None:
    t = ibis.table({"id": "int64"}, name="t")
    null = ibis.literal(None, type="int64")
    con = sv.connect(engine="polars")
    con.put("t", ROWS)
    for x, want, arrow in (
        (ibis.array([null]).map(lambda e: e), [None], pa.int64()),
        (ibis.array([t.id]).map(lambda _: ibis.array([null])), [[None]], pa.list_(pa.int64())),
        (ibis.array([null]).map(lambda e: ibis.array([e])), [[None]], pa.list_(pa.int64())),
    ):
        got = sv.verify(t.select(o=x)).run(con, "polars", unverified=True)["o"]
        assert got.to_pylist() == [want, want]
        assert pa.types.is_nested(arrow) == pa.types.is_nested(got.type.value_type)
        assert (
            got.type.value_type.value_type if want == [[None]] else got.type.value_type
        ) == pa.int64()


def test_an_empty_list_literal_is_refused_with_a_way_that_works() -> None:
    """The message told the user to write the cast that it refused (#6797)."""
    for literal in ("[]", "[]::INTEGER[]", "CAST([] AS VARCHAR[])"):
        with pytest.raises(
            UnsupportedError, match="with or without a cast.*write this step in Ibis"
        ):
            sv.verify(f"SELECT {literal} AS o FROM t", tables={"t": ROWS.schema})
    con = sv.connect(engine="duckdb")
    con.put("t", ROWS)
    t = ibis.table({"id": "int64"}, name="t")
    got = sv.verify(t.select(o=ibis.literal([], type="array<int64>"))).run(con, "duckdb")
    assert got["o"].to_pylist() == [[], []]
