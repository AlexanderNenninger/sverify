"""A run returns the report's type for the numbers inside a list or a struct, on every engine
(ruling 675 A4, #6737)."""

import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED

I8, I16, I32, I64, F32 = pa.int8(), pa.int16(), pa.int32(), pa.int64(), pa.float32()
ROWS = pa.table(
    {
        "id": pa.array([1, 2, 3, 4], I64),
        "n": pa.array([5, -(2**31), 2**31 - 1, None], I32),
        "tiny": pa.array([[-128, None], [], None, [127]], pa.list_(I8)),
        "small": pa.array([[-(2**15), None], [], None, [2**15 - 1]], pa.list_(I16)),
        "xs": pa.array([[-(2**31), None], [], None, [2**31 - 1]], pa.list_(I32)),
        "big": pa.array([[-(2**63), None], [], None, [2**63 - 1]], pa.list_(I64)),
        "deep": pa.array([[[1], None], [], None, [[None]]], pa.list_(pa.list_(I32))),
        "f": pa.array([[0.5], [None], None, []], pa.list_(F32)),
        "s": pa.array([{"a": 1}, {"a": None}, None, {"a": 2}], pa.struct({"a": I16})),
    }
)
CASES = {
    "tiny": pa.list_(I8),
    "small": pa.list_(I16),
    "xs": pa.list_(I32),
    "big": pa.list_(I64),
    "deep": pa.list_(pa.list_(I32)),
    "f": pa.list_(F32),
    "CASE WHEN id = 1 THEN xs END": pa.list_(I64),
    "CAST([n] AS INTEGER[])": pa.list_(I32),
    "CAST(xs AS BIGINT[])": pa.list_(I64),
}


def _plain(t: pa.DataType) -> pa.DataType:
    """`t` without an engine's names of a list's elements."""
    if pa.types.is_struct(t):
        return pa.struct([(f.name, _plain(f.type)) for f in t])
    listed = pa.types.is_list(t) or pa.types.is_large_list(t)
    return pa.list_(_plain(t.value_type)) if listed else t


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("rows", [4, 0])
def test_a_run_has_the_reports_types_inside_a_list(rows: int, engine: str) -> None:
    con = sv.connect("duckdb")
    con.put("t", ROWS.slice(0, rows))
    columns = ", ".join(f"{e} AS c{i}" for i, e in enumerate(CASES))
    report = sv.verify(f"SELECT id, {columns} FROM t ORDER BY id", tables={"t": ROWS.schema})
    out = report.run(con, engine)
    for i, (e, want) in enumerate(CASES.items()):
        assert _plain(report.output[f"c{i}"].to_pyarrow()) == want, e
        assert _plain(out.schema.field(f"c{i}").type) == want, e
        if e in ROWS.column_names:
            assert out[f"c{i}"].to_pylist() == ROWS[e].to_pylist()[:rows], e
    assert out["c7"].to_pylist() == [[n] for n in ROWS["n"].to_pylist()[:rows]]


def test_a_run_has_the_reports_types_inside_a_struct() -> None:
    """Polars alone runs a plan that returns a struct."""
    pytest.importorskip("sverify_polars")
    con = sv.connect("duckdb")
    con.put("t", ROWS)
    out = sv.verify("SELECT id, s FROM t ORDER BY id", tables={"t": ROWS.schema}).run(con, "polars")
    assert _plain(out.schema.field("s").type) == pa.struct({"a": I16})
    assert out["s"].to_pylist() == ROWS["s"].to_pylist()


@pytest.mark.parametrize(
    "declared, given, value",
    [
        (pa.list_(I8), pa.list_(I64), [300]),
        (pa.list_(pa.list_(I8)), pa.list_(pa.list_(I64)), [[300]]),
        (pa.struct({"a": I8}), pa.struct({"a": I64}), {"a": 300}),
    ],
    ids=["list", "nested", "struct"],
)
def test_a_value_beyond_the_reports_type_raises(
    declared: pa.DataType, given: pa.DataType, value: object
) -> None:
    """The run converts with a check: no value wraps."""
    report = sv.verify("SELECT o FROM t", tables={"t": pa.schema({"o": declared})})
    with pytest.raises(pa.ArrowInvalid, match="300 not in range"):
        report._declared_widths(pa.table({"o": pa.array([value], given)}))
