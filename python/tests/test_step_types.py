"""What a step may assume of the step before it: the types that step's plan gives, and what is
proved of its result (#5685). Ibis gives a product of decimals too few places, and a step that
took this type for true proved `p <= 0` of a `p` of 0.0005."""

from collections.abc import Callable
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _
from ibis.common.exceptions import IbisTypeError

import sverify as sv
from _engines import PROFILED
from sverify.contracts import UnprovedWarning, provenance
from sverify.io import DeltaSink, DeltaSource
from sverify.report import UnsupportedError, VerificationError

TYPES = {
    "k": "int64",
    "i8": "int8",
    "i32": "int32",
    "x": "float64",
    "f": "float32",
    "d": "decimal(9,2)",
    "e": "decimal(4,2)",
    "z": "decimal(6,0)",
    "w": "decimal(38,0)",
    "s": "string",
    "day": "date",
}
T = ibis.table(TYPES, name="t")
NOT_NULL = {"t": [_[c].notnull() for c in TYPES]}

type Value = Callable[[Any], Any]


def first(value: Value, how: str | None = None, ensures: Any = (), requires: Any = ()) -> Any:
    """A step that computes `v`, per row or as the aggregate `how` per key."""

    def step(t: Any) -> Any:
        if how is None:
            return t.select("k", v=value(t))
        return t.group_by("k").agg(v=getattr(value(t), how)())

    needs = {"t": [*NOT_NULL["t"], *requires]}
    return sv.transform(requires=needs, ensures=list(ensures))(step)(T)


def then(table: Any, query: Value, ensures: Any = ()) -> Any:
    @sv.transform(ensures=list(ensures))
    def later(u: Any) -> Any:
        return query(u)

    later(table)
    return later.report


def proved(table: Any, query: Value, ensures: Any = ()) -> bool:
    try:
        then(table, query, ensures)
    except VerificationError:
        return False
    return True


def small(u: Any) -> Any:
    return u.filter(u.v < D("0.01")).select("k", "v")


# -- false proofs -----------------------------------------------------------------

#: First steps whose Ibis type has fewer places than the values.
ROUNDED: dict[str, tuple[Value, str | None]] = {
    "product": (lambda t: t.d * t.e, None),
    "by a constant": (lambda t: t.d * D("1.555"), None),
    "sum": (lambda t: t.d * t.e, "sum"),
    "max": (lambda t: t.d * t.e, "max"),
    "mean": (lambda t: t.d, "mean"),
    "double or decimal": (lambda t: ibis.coalesce(t.x, t.d), None),
}


@pytest.mark.parametrize("name", ROUNDED)
def test_a_bound_that_only_ibis_s_type_gives_is_not_proved(name: str) -> None:
    """`v < 0.01` gives `v <= 0` for a value of two decimal places alone."""
    assert not proved(first(*ROUNDED[name]), small, [_.v <= 0])


@pytest.mark.parametrize("name", ["d + d", "i8 * d"])
def test_ibis_s_type_has_too_few_whole_digits(name: str) -> None:
    value: Value = {"d + d": lambda t: t.d + t.d, "i8 * d": lambda t: t.i8 * t.d}[name]
    bound = [_.v <= D("9999999.99")]
    assert not proved(first(value), lambda u: u.select("k", "v"), bound)


def test_a_cast_product_stays_proved() -> None:
    """The cast says what the column holds. Rounded to 2 places the bound is true."""
    cast = first(lambda t: (t.d * t.e).cast("decimal(18, 2)"))
    assert proved(cast, small, [_.v <= 0])


def test_a_pipeline_over_a_product_is_refused(tmp_path: Path) -> None:
    write_deltalake(
        str(tmp_path / "t"),
        pa.table(
            {
                "k": [1],
                "a": pa.array([D("0.01")], pa.decimal128(9, 2)),
                "b": pa.array([D("0.05")], pa.decimal128(4, 2)),
            }
        ),
    )

    @sv.transform()
    def product(t: Any) -> Any:
        return t.select("k", v=t.a * t.b)

    @sv.transform(ensures=[_.v <= 0])
    def low(product: Any) -> Any:
        return small(product)

    made = product(DeltaSource(str(tmp_path / "t")))
    for upstream in (made, made.write(DeltaSink(str(tmp_path / "product")))):
        with pytest.raises(VerificationError, match="not proved"):
            low(upstream)


# -- the types --------------------------------------------------------------------

NUMBERS = ["i8", "i32", "k", "f", "x", "d", "e", "z"]
OPERATIONS: dict[str, Callable[[Any, Any], Any]] = {
    "+": lambda a, b: a + b,
    "*": lambda a, b: a * b,
    "-": lambda a, b: a - b,
    "coalesce": lambda a, b: ibis.coalesce(a, b),
    "case": lambda a, b: (a > 1).ifelse(a, b),
    "greatest": lambda a, b: ibis.greatest(a, b),
    "least": lambda a, b: ibis.least(a, b),
}


@pytest.mark.parametrize("name", OPERATIONS)
def test_the_next_step_reads_the_types_of_the_proof(name: str) -> None:
    """Over the pairs of numeric types: the table a step reads declares what the checker gives
    the earlier step's output, and shows the user's expression Ibis's type."""
    apart = compared = 0
    for a in NUMBERS:
        for b in NUMBERS:
            try:
                made = first(lambda t, a=a, b=b: OPERATIONS[name](t[a], t[b]))
            except (IbisTypeError, UnsupportedError, VerificationError):
                continue
            compared += 1

            @sv.transform(on_unproved="warn")
            def later(u: Any) -> Any:
                return u.select("k", "v")

            seen = later(made)
            made_by = provenance(made)
            assert made_by is not None and later.report is not None
            held = made_by.report.output["v"]
            assert later.report.output["v"] == held, (a, name, b)
            assert seen.v.type() == made.v.type()
            apart += held.copy(nullable=True) != made.v.type()
    assert compared >= 20
    assert apart


#: The largest value of each column, an integer's too.
LARGEST = {"d": D("9999999.99"), "e": D("99.99"), "z": D(999999), "w": D(10**38 - 1)}
LARGEST["k"] = D(2**63 - 1)
#: What each operation may give for the values `a` and `b`.
VALUES: dict[str, Callable[[D, D], tuple[D, ...]]] = {
    "+": lambda a, b: (a + b,),
    "-": lambda a, b: (a - b,),
    "*": lambda a, b: (a * b,),
    "coalesce": lambda a, b: (a, b),
    "case": lambda a, b: (a, b),
    "greatest": lambda a, b: (max(a, b),),
    "least": lambda a, b: (min(a, b),),
}


@pytest.mark.parametrize("name", OPERATIONS)
def test_the_declared_type_holds_the_values(name: str) -> None:
    """Of the operation on two columns, and on a column and a literal of more digits."""
    literal = D("5000.25")
    # 38 digits have no room for a sum or a product, which then raises.
    columns = [c for c in LARGEST if c != "w" or name not in "+-*"]
    compared = 0
    for a in columns:
        for b in [*columns, None]:
            if a == b == "k":  # an integer
                continue

            def step(t: Any, a: str = a, b: str | None = b) -> Any:
                return OPERATIONS[name](t[a], literal if b is None else t[b])

            # `w` has no room for the literal's places without a bound.
            largest = D(10**36 - 1) if a == "w" and b is None else LARGEST[a]
            bounds = [_.w <= largest, _.w >= largest.copy_negate()] if largest != LARGEST[a] else []
            try:
                made_by = provenance(first(step, requires=bounds))
            except (IbisTypeError, UnsupportedError):  # no type for the pair
                continue
            assert made_by is not None
            held = made_by.report.output["v"]
            compared += 1
            assert held.is_decimal(), (a, b, held)
            x, y = largest, literal if b is None else LARGEST[b]
            signed = [(i, j) for i in (x, x.copy_negate()) for j in (y, y.copy_negate())]
            for value in (v for i, j in signed for v in VALUES[name](i, j)):
                _sign, digits, places = value.as_tuple()
                assert isinstance(places, int) and -places <= held.scale, (a, b, held, value)
                assert len(digits) + places <= held.precision - held.scale, (a, b, held, value)
    assert compared >= 10


@pytest.mark.parametrize("name", ["greatest", "least"])
@pytest.mark.parametrize("other", ["d", D("5000.25")], ids=["a column", "a literal"])
def test_a_bound_of_the_narrower_argument_is_not_proved(name: str, other: Any) -> None:
    made = first(lambda t: OPERATIONS[name](t.e, t[other] if other == "d" else other))
    bound = [_.v <= D("99.99")] if name == "greatest" else [_.v >= D("-99.99")]
    if name == "greatest" or other == "d":
        assert not proved(made, lambda u: u.select("k", "v"), bound)


@pytest.mark.parametrize("wider_first", [True, False])
def test_a_bound_of_one_side_of_a_union_is_not_proved(wider_first: bool) -> None:
    @sv.transform(requires=NOT_NULL)
    def step(t: Any) -> Any:
        sides = [t.select("k", v=t.e + t.e), t.select("k", v=t.e)]
        one, other = sides if wider_first else sides[::-1]
        return one.union(other)

    assert not proved(step(T), lambda u: u.select("k", "v"), [_.v <= D("99.99")])
    assert proved(step(T), lambda u: u.select("k", "v"), [_.v <= D("999.99")])


BESIDE_A_LITERAL: dict[str, Value] = {
    "greatest": lambda t: ibis.greatest(t.z, 10**9),
    "greatest, literal first": lambda t: ibis.greatest(10**9, t.z),
    "case": lambda t: (t.k > 1).ifelse(t.z, 10**9),
}


@pytest.mark.parametrize("name", BESIDE_A_LITERAL)
def test_a_bound_of_a_column_beside_an_integer_literal_is_not_proved(name: str) -> None:
    made = first(BESIDE_A_LITERAL[name])
    assert not proved(made, lambda u: u.select("k", "v"), [_.v <= 999_999])
    assert proved(made, lambda u: u.select("k", "v"), [_.v < 10**10])


UNREAD: dict[str, Value] = {
    "hash": lambda t: t.s.hash(),
    "random": lambda t: ibis.random(),
}


@pytest.mark.parametrize("name", UNREAD)
def test_an_expression_that_sverify_cannot_read_has_ibis_s_types(name: str) -> None:
    @sv.transform()
    def later(u: Any) -> Any:
        return u.select("k", "v")

    made = later(T.drop("day").mutate(v=UNREAD[name](T)))
    assert later.report is not None and later.report.verdict == "proved"
    assert made.v.type().is_numeric()


def at_most(column: str, bound: str) -> tuple[Value, list[Any]]:
    """A step that keeps `column`, and the bound for it, or NULL."""
    return lambda u: u.select("k", column), [_[column].isnull() | (_[column] <= D(bound))]


def test_and_hands_on_the_decimals_of_the_step_before() -> None:
    made = first(lambda t: t.d * t.e)
    beside = made.mutate(r=ibis.random())
    assert not proved(beside, *at_most("v", "9999999.99"))
    assert proved(beside, *at_most("v", "9999999999.9999"))


def test_and_the_wider_decimal_of_a_union() -> None:
    sums, plain = first(lambda t: t.d + t.d), first(lambda t: t.d)
    for one, other in [(sums, plain), (plain, sums)]:
        beside = one.union(other).mutate(r=ibis.random())
        assert not proved(beside, *at_most("v", "9999999.99"))
        assert proved(beside, *at_most("v", "99999999.99"))


OTHER = ibis.table({"k": "int64", "d": "!decimal(12,2)"}, name="o")
NARROW = ibis.table({"k": "int64", "d": "!decimal(9,2)"}, name="n")
#: Tables that sverify can't read, with a decimal `d` of 12 digits at most.
READS: dict[str, Callable[[Any], Any]] = {
    "sample": lambda t: t,
    "filter, sort, limit": lambda t: t.filter(t.k > 0).order_by("k").limit(5),
    "inner join": lambda t: NARROW.select("k").join(t, "k"),
    "left join": lambda t: NARROW.select("k").join(t, "k", how="left")[["k", "d"]],
    "left side": lambda t: t.join(NARROW.select("k", x="d"), "k", how="left").select("k", "d"),
    "view": lambda t: t.view(),
    "group key": lambda t: t.group_by("d").agg(k=t.k.max()),
    "largest": lambda t: t.group_by("k").agg(d=t.d.max()),
    "distinct on": lambda t: t.distinct(on="k"),
    "drop_null": lambda t: t.drop_null(),
    "union": lambda t: t.union(OTHER),
}


@pytest.mark.parametrize("name", READS)
def test_a_decimal_read_through_such_an_expression_keeps_its_type(name: str) -> None:
    unread = READS[name](OTHER.sample(0.5))
    assert not proved(unread, *at_most("d", "9999999.99"))
    assert proved(unread, *at_most("d", "9999999999.99"))
    # NOT NULL of the source isn't NOT NULL of a join's optional side.
    assert not proved(unread, lambda u: u.select("k", "d"), [_.d.notnull()])


def test_unless_it_computes_a_decimal() -> None:
    """Whose type may have too few digits."""

    @sv.transform()
    def later(u: Any) -> Any:
        return u.select("k")

    with pytest.raises(UnsupportedError, match="hash"):
        later(T.drop("day").mutate(v=T.s.hash(), p=T.d * T.e))


# -- what is handed on ------------------------------------------------------------

INTEGERS: dict[str, Value] = {
    "year": lambda t: t.day.year(),
    "length": lambda t: t.s.length(),
    "sum of two": lambda t: t.i8 + t.i8,
    "case": lambda t: (t.i8 > 5).ifelse(t.i8, 0),
    "product": lambda t: t.i8 * t.i8,
}


@pytest.mark.parametrize("name", INTEGERS)
def test_arithmetic_on_an_integer_of_the_step_before_is_proved(name: str) -> None:
    """The checker types each as 64 bits; its range says that twice as much, and 1 more, fit."""
    assert proved(first(INTEGERS[name]), lambda u: u.select("k", v=u.v * 2))
    report = then(first(INTEGERS[name]), lambda u: u.select("k", v=u.v + 1))
    assert "Proved of the steps before:\n  u: v is NULL or in [" in str(report)
    assert "checks on the data" not in str(report)


def test_the_range_of_ibis_s_type_is_proved_of_a_narrow_product() -> None:
    made = first(INTEGERS["product"])
    assert proved(made, lambda u: u.select("k", "v"), [_.v <= 32767])
    assert not proved(made, lambda u: u.select("k", "v"), [_.v <= 16000])


def test_an_integer_with_no_proved_range_hands_none_on() -> None:
    """`t.k` may be 2^63 - 1."""
    made = first(lambda t: t.k)
    assert not proved(made, lambda u: u.select("k", v=u.v + 1))


def test_an_ensures_gives_a_bound_of_a_decimal_back() -> None:
    """Ibis types `int8 * decimal(4,2)` as decimal(4,2), which bounded it by itself."""

    def product(t: Any) -> Any:
        return t.i8 * t.e

    def same(u: Any) -> Any:
        return u.select("k", "v")

    bound = [_.v <= 100_000]
    assert not proved(first(product), same, bound)
    assert proved(first(product, ensures=bound), same, bound)


def test_an_ensures_bounds_a_double_for_a_sum() -> None:
    def step(t: Any) -> Any:
        return t.select("k", v=t.x + t.d)

    bounded = {"t": [*NOT_NULL["t"], _.x.between(0, 1e6), _.d.between(0, 100_000)]}

    def total(u: Any) -> Any:
        return u.group_by("k").agg(v=u.v.sum())

    assert not proved(sv.transform(requires=bounded)(step)(T), total)
    stated = sv.transform(requires=bounded, ensures=[_.v.between(0, 2e6)])
    assert proved(stated(step)(T), total)


def test_an_unproved_step_hands_nothing_on() -> None:
    """Its `ensures` isn't assumed, and neither is a range."""

    @sv.transform(requires=NOT_NULL, ensures=[_.v >= 0], on_unproved="warn")
    def unproved(t: Any) -> Any:
        return t.select("k", v=t.i8 + t.i8)

    with pytest.warns(UnprovedWarning):
        made = unproved(T)
    made_by = provenance(made)
    assert made_by is not None
    assert made_by.handed_on == []
    assert not proved(made, lambda u: u.select("k", v=u.v + 1))


def test_a_table_of_an_unverified_run_hands_nothing_on(tmp_path: Path) -> None:
    """Neither its node nor the stored table says anything of the values but their types."""
    source, stored = str(tmp_path / "t"), str(tmp_path / "made")
    write_deltalake(source, pa.table({"k": [1], "n": [5]}))

    @sv.transform(requires={"t": [_.k.notnull(), _.n.notnull()]}, on_unproved="warn")
    def unverified(t: Any) -> Any:
        return t.select("k", v=t.n + 1)

    def plus_one(u: Any) -> Any:
        return u.select("k", v=u.v + 1)

    with pytest.warns(UnprovedWarning):
        node = unverified(DeltaSource(source)).write(DeltaSink(stored))
        node.refresh(engine="duckdb")
    assert DeltaTable(stored).to_pyarrow_table().to_pylist() == [{"k": 1, "v": 6}]
    for table in (node, DeltaSource(stored)):

        @sv.transform(on_unproved="warn")
        def later(u: Any) -> Any:
            return plus_one(u)

        with pytest.warns(UnprovedWarning):
            report = later(table).report
        assert report._handed_on == {}
        assert not report._proved


def test_a_changed_step_hands_its_own_range_on() -> None:
    """The range is proved of the step as it is now, not kept with the stored table."""

    def plus_one(u: Any) -> Any:
        return u.select("k", v=u.v + 1)

    assert proved(first(lambda t: t.day.year()), plus_one)
    assert not proved(first(lambda t: t.k), plus_one)


def test_a_single_step_asks_the_checker_nothing_more(monkeypatch: pytest.MonkeyPatch) -> None:
    from sverify import contracts

    asked: list[str] = []
    verify = contracts.ContractedTransform._verify

    def counted(self: Any, body: Any, assumptions: Any, ensures: Any, tag: str, *a: Any, **k: Any):
        asked.append(tag)
        return verify(self, body, assumptions, ensures, tag, *a, **k)

    monkeypatch.setattr(contracts.ContractedTransform, "_verify", counted)
    made = first(lambda t: t.day.year())
    assert "ranges" not in asked
    then(made, lambda u: u.select("k", v=u.v + 1))
    assert asked.count("ranges") == 2  # `k` has 64 bits: a question of its own


# -- running ----------------------------------------------------------------------

CHAINS: dict[str, tuple[Value, Value]] = {
    "sum of a product": (lambda t: t.d * t.e, lambda u: u.group_by("k").agg(v=u.v.sum())),
    "mean of a product": (lambda t: t.d * t.e, lambda u: u.group_by("k").agg(v=u.v.mean())),
    "total of a product": (lambda t: t.d * t.e, lambda u: u.agg(v=u.v.sum())),
    "product + 1": (lambda t: t.d * t.e, lambda u: u.select("k", v=u.v + 1)),
    "small product": (lambda t: t.d * t.e, small),
    "minus an int8": (lambda t: t.i8 + t.i8, lambda u: u.select("k", v=-u.v)),
    "float32": (lambda t: t.f, lambda u: u.select("k", v=u.v.cast("float64"))),
    "year + 1": (lambda t: t.day.year(), lambda u: u.select("k", v=u.v + 1)),
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", CHAINS)
def test_a_step_over_a_stored_step_gives_what_one_step_gives(
    name: str, engine: str, tmp_path: Path
) -> None:
    """Polars stopped at the sum of a stored product: its column has 4 places, and the plan
    expected 2 (#5683). It holds an int8 and a float32 wider than the plan says."""
    from datetime import date

    value, query = CHAINS[name]
    schema = pa.schema(
        [
            ("k", pa.int64()),
            ("i8", pa.int8()),
            ("f", pa.float32()),
            ("d", pa.decimal128(9, 2)),
            ("e", pa.decimal128(4, 2)),
            ("day", pa.date32()),
        ]
    )
    rows = [
        (1, 127, 0.1, D("0.01"), D("0.05"), date(2024, 2, 29)),
        (1, 5, 2.5, D("4.25"), D("0.15"), date(1999, 12, 31)),
        (2, -128, -0.3, D("8.01"), D("0.07"), date(2030, 1, 1)),
    ]
    source = str(tmp_path / "t")
    write_deltalake(
        source,
        pa.Table.from_pylist([dict(zip(schema.names, r, strict=True)) for r in rows], schema),
    )
    present = {"t": [_[c].notnull() for c in schema.names]}

    @sv.transform(requires=present)
    def made(t: Any) -> Any:
        return t.select("k", v=value(t))

    @sv.transform()
    def last(made: Any) -> Any:
        return query(made)

    @sv.transform(requires=present)
    def fused(t: Any) -> Any:
        return query(t.select("k", v=value(t)))

    two = last(made(DeltaSource(source)).write(DeltaSink(str(tmp_path / "made"))))
    two.write(DeltaSink(str(tmp_path / "two"))).refresh(engine=engine)
    fused(DeltaSource(source)).write(DeltaSink(str(tmp_path / "one"))).refresh(engine=engine)

    def stored(at: str) -> list[Any]:
        return sorted(
            tuple(r.values()) for r in DeltaTable(str(tmp_path / at)).to_pyarrow_table().to_pylist()
        )

    assert stored("two") == stored("one")


@pytest.mark.parametrize("engine", PROFILED)
def test_a_step_over_a_stored_double_reads_a_table(engine: str, tmp_path: Path) -> None:
    """Ibis types a double plus a decimal as a decimal. The stored table is one fixed table
    whatever its types, so no rerun of the step that made it has to give the same doubles."""
    source = str(tmp_path / "t")
    amounts = pa.array([D("0.01"), D("4.25")], pa.decimal128(9, 2))
    write_deltalake(source, pa.table({"k": [1, 2], "x": [0.5, 1.25], "d": amounts}))

    @sv.transform(requires={"t": [_.k.notnull(), _.x.notnull(), _.d.notnull()]})
    def made(t: Any) -> Any:
        return t.select("k", v=t.x + t.d)

    @sv.transform()
    def last(made: Any) -> Any:
        return made.filter(made.k > 1)

    node = last(made(DeltaSource(source)).write(DeltaSink(str(tmp_path / "made"))))
    node.write(DeltaSink(str(tmp_path / "last"))).refresh(engine=engine)
    assert DeltaTable(str(tmp_path / "last")).to_pyarrow_table().to_pylist() == [{"k": 2, "v": 5.5}]
