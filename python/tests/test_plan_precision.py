"""A column of a precision other than microseconds or nanoseconds is refused by the checker
(#2004), and nanoseconds are a kind of their own (D61): a plan that compares
`precision_timestamp(9)` with `precision_timestamp(6)` would compare raw counts of different
units."""

import json

import ibis
import pytest

from sverify._checker import run_checker
from sverify.ibis_substrait import to_substrait_json

T = ibis.table({"a": "timestamp", "b": "timestamp"}, name="t")


def _patched(precision: int, tag: str = "precisionTimestamp") -> str:
    plan = json.loads(to_substrait_json(T.filter(T.a > T.b)))

    # The first column of the table's schema.
    schema = next(iter(_reads(plan)))["baseSchema"]["struct"]["types"]
    schema[0][tag]["precision"] = precision
    return json.dumps(plan)


def _reads(x):
    if isinstance(x, dict):
        if "namedTable" in x:
            yield x
        for v in x.values():
            yield from _reads(v)
    elif isinstance(x, list):
        for v in x:
            yield from _reads(v)


def test_microseconds_are_read():
    code, _, err = run_checker((), _patched(6))
    assert code in (0, 4), err


@pytest.mark.parametrize("precision", [0, 3])
def test_a_precision_other_than_microseconds_is_refused(precision):
    code, _, err = run_checker((), _patched(precision))
    assert code != 0 and "microseconds" in err, (code, err)


def test_nanoseconds_compared_with_microseconds_are_refused():
    code, _, err = run_checker((), _patched(9))
    assert code != 0 and "nanoseconds" in err and "2262-04-11" in err, (code, err)


def _casts(x):
    if isinstance(x, dict):
        if "cast" in x:
            yield x["cast"]
        for v in x.values():
            yield from _casts(v)
    elif isinstance(x, list):
        for v in x:
            yield from _casts(v)


@pytest.mark.parametrize("precision", [0, 3])
def test_a_cast_to_a_coarser_timestamp_is_refused(precision):
    """An external plan's `CAST(d AS precision_timestamp(p))` floors to that unit (D61), which the
    model does not state: it is refused, not read as a no-op."""
    t = ibis.table({"d": "date", "a": "timestamp"}, name="t")
    plan = json.loads(to_substrait_json(t.filter(t.d.cast("timestamp") > t.a)))
    (cast,) = _casts(plan)
    cast["type"]["precisionTimestamp"]["precision"] = precision
    code, _, err = run_checker((), json.dumps(plan))
    assert code != 0 and "cast" in err.lower(), (code, err)


# A virtual table's timestamp cell has its column's precision, and its value is the count in
# that unit (ruling 457): a nanosecond column's cells are counts of nanoseconds at precision 9.
NS = ibis.table({"n": "timestamp(9)", "k": "timestamp(9)"}, name="t")
NANOS = 1199145601889268321  # 2008-01-01 00:00:01.889268321


def _values(plan: dict, cells: list[dict]) -> str:
    """`plan` with each read of `t` (an export reads it in each of its plans) replaced by a
    virtual table of one row, `cells`."""
    reads = list(_reads(plan))
    assert reads
    for read in reads:
        del read["namedTable"]
        read["virtualTable"] = {"expressions": [{"fields": [{"literal": c} for c in cells]}]}
    return json.dumps(plan)


def _cell(precision: int, value: int) -> dict:
    return {"precisionTimestamp": {"precision": precision, "value": str(value)}}


def test_a_nanosecond_cell_is_read_and_written_with_its_nanoseconds():
    from sverify._lean_eval import lean_values

    plan = _values(json.loads(to_substrait_json(NS)), [_cell(9, NANOS), _cell(9, NANOS + 1)])
    assert lean_values(plan) == [(NANOS, NANOS + 1)]
    code, out, err = run_checker(("--write",), plan)
    assert code == 0, err
    assert json.dumps(_cell(9, NANOS)).replace(" ", "") in out.replace(" ", ""), out


def test_a_list_cell_of_nanoseconds_is_read_with_its_nanoseconds():
    """A `list<timestamp(9)>` cell's elements have the column's precision, a NULL among them
    (Polars's `test_rolling_group_by_extrema[dtype8]`)."""
    from sverify._lean_eval import lean_values

    plan = json.loads(to_substrait_json(ibis.table({"l": "array<timestamp(9)>"}, name="t")))
    null = {"null": {"precisionTimestamp": {"precision": 9}}}
    cell = {"list": {"values": [_cell(9, NANOS), null]}}
    assert lean_values(_values(plan, [cell])) == [([NANOS, None],)]


def test_a_pandas_timestamp_keeps_its_nanoseconds():
    """Arrow gives a `timestamp[ns]` value as a pandas `Timestamp`: its sub-microsecond part
    is part of the cell."""
    pd = pytest.importorskip("pandas")
    from sverify._lean_eval import lean_values, with_tables

    plan = json.loads(to_substrait_json(NS))
    t = pd.Timestamp(NANOS, unit="ns")
    rows = {"t": [(t, t)]}
    assert lean_values(json.dumps(with_tables(plan, rows))) == [(NANOS, NANOS)]


def test_a_zoned_nanosecond_cell_is_written_with_its_zone():
    """A cell of a `precision_timestamp_tz(9)` column is written as one, as the parser checks
    a cell against its column."""
    plan = json.loads(to_substrait_json(NS))
    (read,) = _reads(plan)
    types = read["baseSchema"]["struct"]["types"]
    for i, ty in enumerate(types):
        types[i] = {"precisionTimestampTz": ty["precisionTimestamp"]}
    cell = {"precisionTimestampTz": {"precision": 9, "value": str(NANOS)}}
    code, out, err = run_checker(("--write",), _values(plan, [cell, cell]))
    assert code == 0, err
    assert json.dumps(cell).replace(" ", "") in out.replace(" ", ""), out


@pytest.mark.parametrize(
    ("column", "cell"),
    [
        (9, _cell(6, NANOS // 1000)),
        (9, {"timestamp": str(NANOS // 1000)}),
        (6, _cell(9, NANOS)),
    ],
    ids=["micros-in-nanos", "old-timestamp-in-nanos", "nanos-in-micros"],
)
def test_a_cell_of_another_precision_than_its_column_is_refused(column, cell):
    plan = json.loads(to_substrait_json(NS if column == 9 else T))
    code, _, err = run_checker((), _values(plan, [cell, cell]))
    assert code != 0 and "VALUES column 0 cannot hold" in err, (code, err)


def test_a_literal_finer_than_microseconds_in_an_expression_is_refused():
    """Outside a virtual table a literal has the kind of microseconds, so a count of
    nanoseconds there would compare with microseconds (#2004)."""
    plan = json.loads(to_substrait_json(T.filter(T.a > ibis.timestamp("2008-01-01 00:00:01"))))
    (lit,) = (
        x["literal"]["precisionTimestamp"]
        for x in _objects(plan)
        if "precisionTimestamp" in x.get("literal", {})
    )
    lit["precision"], lit["value"] = 9, str(int(lit["value"]) * 1000)
    code, _, err = run_checker((), json.dumps(plan))
    assert code != 0 and "finer than microseconds" in err and "2262-04-11" in err, (code, err)


def _export() -> dict:
    import sverify as sv

    e = NS.filter(NS.n <= NS.k).select("n", "k")
    return json.loads(sv.verify(e, ensures=[e.n <= e.k]).to_substrait())


def test_an_export_over_nanosecond_values_is_read_back():
    """`Report.from_substrait` of a plan another producer wrote: a nanosecond column's cells at
    precision 9 are read with their nanoseconds."""
    import sverify as sv

    good = _values(_export(), [_cell(9, NANOS), _cell(9, NANOS + 1)])
    assert sv.Report.from_substrait(good).verdict == "proved"


def test_an_export_with_mislabelled_nanosecond_cells_is_refused():
    """A cell labelled microseconds in a nanosecond column is malformed: refused, where the
    checker read its count as nanoseconds, a factor of 1,000 off. (The older `timestamp`
    literal has no field in Substrait's protobuf, which `from_substrait` reads, so it reaches
    the checker only as JSON: `test_a_cell_of_another_precision_than_its_column_is_refused`.)"""
    import sverify as sv

    cell = _cell(6, NANOS // 1000)
    with pytest.raises(ValueError, match="cannot hold"):
        sv.Report.from_substrait(_values(_export(), [cell, cell]))


def test_the_counterexample_search_finds_one_over_nanosecond_columns():
    """The search's datetimes go into a nanosecond column as counts of nanoseconds at
    precision 9, and come back as the same datetimes."""
    import datetime as dt

    import sverify as sv

    e = NS.filter(NS.n <= NS.k).select("n", "k")
    found = sv.verify(e, ensures=[e.n < e.k]).ensures[0].counterexample
    assert found is not None
    ((n, k),) = found.output
    assert n == k and isinstance(n, dt.datetime), found


def _objects(x):
    if isinstance(x, dict):
        yield x
        for v in x.values():
            yield from _objects(v)
    elif isinstance(x, list):
        for v in x:
            yield from _objects(v)
