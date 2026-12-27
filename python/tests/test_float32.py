"""float32 (REAL) columns and constants (#1908): sverify reads them, compares,
orders, groups and passes them through, and casts them to double; arithmetic on
them rounds to 32 bits, which the model does not have yet (#417), so it is
refused with the step named. A run returns float32 where `Report.output` says
float32, on every engine."""

import json
import math
import re
import struct
from typing import Any

import duckdb
import ibis
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify._unsupported import Unsupported
from sverify.engine import plan_json_over, written_plan
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import plan_digest

T = ibis.table({"f": "float32", "d": "float64", "i": "int64"}, name="t")
DATA = pa.table(
    {
        "f": pa.array([0.3, 0.1, None, -2.7, 1e30], pa.float32()),
        "d": [0.1, 0.2, 0.3, 0.4, 0.5],
        "i": [1, 2, 3, 4, 5],
    }
)
F32 = [0.30000001192092896, 0.10000000149011612, None, -2.700000047683716, 1.0000000150474662e30]

#: What each query gives on DATA, and the type of its column `x`.
READS = {
    "passed through": (lambda t: t.select(x=t.f), F32, pa.float32()),
    "compared": (
        lambda t: t.filter(t.f > ibis.literal(0.1, "float32")).select(x=t.f),
        [F32[0], F32[4]],
        pa.float32(),
    ),
    # Ibis writes a bare `0.1`, a DECIMAL to DuckDB, which compares at FLOAT (#5483).
    "compared with a float constant": (
        lambda t: t.filter(t.f > 0.1).select(x=t.f),
        [F32[0], F32[4]],
        pa.float32(),
    ),
    "compared as a double": (
        lambda t: t.filter(t.f.cast("float64") > 0.1).select(x=t.f),
        [F32[0], F32[1], F32[4]],
        pa.float32(),
    ),
    "ordered": (
        lambda t: t.order_by("f").select(x=t.f),
        [F32[3], F32[1], F32[0], F32[4], None],
        pa.float32(),
    ),
    "cast to double": (lambda t: t.select(x=t.f.cast("float64")), F32, pa.float64()),
    "max": (lambda t: t.aggregate(x=t.f.max()), [F32[4]], pa.float32()),
    "is null": (
        lambda t: t.select(x=t.f.isnull()),
        [False, False, True, False, False],
        pa.bool_(),
    ),
    "a constant": (
        lambda t: t.select(x=ibis.literal(0.1, "float32")).limit(1),
        [F32[1]],
        pa.float32(),
    ),
}


def run(report, engine):
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    con = sv.connect()
    con.put("t", DATA)
    return report.run(con, engine).column("x")


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", list(READS))
def test_float32_is_read(name, engine):
    build, expected, ty = READS[name]
    report = sv.verify(build(T))
    assert report.issues == [], report.issues
    got = run(report, engine)
    assert got.to_pylist() == expected
    assert got.type == ty


#: Every use whose result depends on the width (ruling 186 P5), and the words
#: its refusal has. (Ibis casts `corr`'s and `cov`'s arguments to double
#: itself, which widens exactly, so those read.)
WIDTH_DEPENDENT = {
    "arithmetic": (lambda t: t.select(x=t.f + 1), r"FLOAT \(fp32\)"),
    "plus a constant": (lambda t: t.select(x=t.f + 0.1), r"FLOAT \(fp32\)"),
    "minus a constant": (lambda t: t.select(x=t.f - 0.1), r"FLOAT \(fp32\)"),
    "times a constant": (lambda t: t.select(x=t.f * 0.1), r"FLOAT \(fp32\)"),
    "division": (lambda t: t.select(x=t.f / 2), r"FLOAT \(fp32\)"),
    "division of two": (lambda t: t.select(x=t.i / t.f), r"FLOAT \(fp32\)"),
    "division, compared": (lambda t: t.filter(t.f / 2 > 0.1), r"FLOAT \(fp32\)"),
    "floor division": (lambda t: t.select(x=t.f // 2), r"FLOAT \(fp32\)"),
    "remainder": (lambda t: t.select(x=t.f % 0.1), r"FLOAT \(fp32\)"),
    "arithmetic on a filled one": (
        lambda t: t.filter(t.f.fill_null(0.7) + 0 >= 0.7),
        r"FLOAT \(fp32\)",
    ),
    "sum of a filled one": (
        lambda t: t.aggregate(x=t.f.fill_null(0.1).sum()),
        r"FLOAT \(fp32\)",
    ),
    "a filled one, collected": (
        lambda t: t.aggregate(x=t.f.fill_null(0.1).collect()),
        r"FLOAT \(fp32\)",
    ),
    "beside a column of a constant": (
        lambda t: t.mutate(k=ibis.literal(0.1)).filter(_.f >= _.k),
        r"FLOAT \(fp32\)",
    ),
    "beside a share of a column": (lambda t: t.filter(t.f > t.i * 0.1), r"FLOAT \(fp32\)"),
    "quantile": (lambda t: t.aggregate(x=t.f.quantile(0.3)), r"FLOAT \(fp32\)"),
    "negation": (lambda t: t.select(x=-t.f), r"FLOAT \(fp32\)"),
    "sum": (lambda t: t.aggregate(x=t.f.sum()), r"FLOAT \(fp32\)"),
    "mean": (lambda t: t.aggregate(x=t.f.mean()), r"FLOAT \(fp32\)"),
    "variance": (lambda t: t.aggregate(x=t.f.var()), r"FLOAT \(fp32\)"),
    "std": (lambda t: t.aggregate(x=t.f.std()), r"FLOAT \(fp32\)"),
    "median": (lambda t: t.aggregate(x=t.f.median()), r"FLOAT \(fp32\)"),
    "round": (lambda t: t.select(x=t.f.round(2)), r"FLOAT \(fp32\)"),
    "cast to a string": (lambda t: t.select(x=t.f.cast("string")), "cast"),
    "cast to a decimal": (lambda t: t.select(x=t.f.cast("decimal(10, 2)")), r"FLOAT \(fp32\)"),
    "cast to float32": (lambda t: t.select(x=t.d.cast("float32")), r"FLOAT \(fp32\)"),
}


@pytest.mark.parametrize("name", list(WIDTH_DEPENDENT))
def test_a_width_dependent_use_of_float32_is_refused(name):
    build, words = WIDTH_DEPENDENT[name]
    with pytest.raises(Unsupported, match=words):
        sv.verify(build(T))


#: A float32 beside a constant (#5483): the comparisons, `x`, have
#: Ibis's own rows on DuckDB, which brings a DECIMAL or an integer to a REAL.
SINGLES = pa.table(
    {
        "f": pa.array([0.1, 0.3, 0.5, 0.7, 16777216.0, 1e-05, None], pa.float32()),
        "d": [0.1, 0.3, 0.5, 0.7, 16777217.0, 1e-05, 0.1],
        "i": list(range(7)),
        "l": pa.array([[0.1, 0.5], [], None, [0.7], [1.0], [None], [0.1]], pa.list_(pa.float32())),
    }
)
BESIDE_A_CONSTANT = {
    "equal": lambda t: t.f == 0.1,
    "not equal": lambda t: t.f != 0.1,
    "at most": lambda t: t.f <= 0.1,
    "less": lambda t: t.f < 0.3,
    "at least, below the double": lambda t: t.f >= 0.7,
    "identical": lambda t: t.f.identical_to(0.1),
    "isin": lambda t: t.f.isin([0.1, 0.5]),
    "isin with an exponent": lambda t: t.f.isin([0.1, 1e-05]),
    "between": lambda t: t.f.between(0.1, 0.3),
    "between with a double": lambda t: t.f.between(0.1, t.d),
    "bucket": lambda t: t.f.bucket([0, 0.1, 0.3, 1]),
    "simple case": lambda t: t.f.cases((0.1, "a"), (0.7, "b"), else_="c"),
    "an exponent": lambda t: t.f == 1e-05,
    "a float32 constant": lambda t: t.f == ibis.literal(0.1, "float32"),
    "a float32 constant with an exponent": lambda t: t.f == ibis.literal(1e-05, "float32"),
    "a constant cast to float32": lambda t: t.f == ibis.literal(0.1).cast("float32"),
    "an exponent cast to float32": lambda t: t.f == ibis.literal(1e-05).cast("float32"),
    "a double beside a float32 constant": lambda t: t.d == ibis.literal(0.1, "float32"),
    "an integer": lambda t: t.f == 16777217,
    "a double column": lambda t: t.f == t.d,
    "nullif": lambda t: t.f.nullif(0.1),
    "nullif with an exponent": lambda t: t.f.nullif(ibis.literal(1e-05, "float32")),
    "nullif, compared": lambda t: t.f.nullif(0.1) == 0.7,
    "coalesce": lambda t: ibis.coalesce(t.f, 0.1),
    "coalesce with a double": lambda t: ibis.coalesce(t.f, t.d, 0.1),
    "coalesce with an exponent": lambda t: ibis.coalesce(t.f, 1e-05),
    "ifelse": lambda t: ibis.ifelse(t.i > 0, t.f, 0.1),
    "cases": lambda t: ibis.cases((t.i > 3, t.f), (t.i > 1, 0.3), else_=0.1),
    "greatest": lambda t: ibis.greatest(t.f, 0.3),
    "least": lambda t: ibis.least(t.f, 0.3),
    "filled, compared": lambda t: t.f.fill_null(0.1) == 0.1,
    "filled twice, compared": lambda t: (
        ibis.ifelse(t.i > 1, t.f.fill_null(0.1), 0.2) == ibis.literal(0.2)
    ),
    "clipped, compared": lambda t: (t.i > 2).ifelse(t.f, 0.5).clip(lower=0) == 0.7,
    "filled and clipped, between": lambda t: t.f.fill_null(0.0001).clip(lower=-1).between(0, 0.1),
    "greatest with an exponent, compared": lambda t: (
        ibis.literal(0.7) < ibis.greatest(t.f, ibis.literal(1e-05, "float32"))
    ),
    "least with an exponent": lambda t: ibis.least(t.f, ibis.literal(1e-05, "float32")) == 1e-05,
    "coalesce with a float32 exponent": lambda t: (
        ibis.coalesce(t.f, ibis.literal(1e-05, "float32")) == 0.1
    ),
    "ifelse with an exponent": lambda t: (
        (t.i > 0).ifelse(t.f, ibis.literal(1e-05, "float32")) == 0.7
    ),
    "two float32 constants": lambda t: (
        ibis.greatest(ibis.literal(0.1, "float32"), ibis.literal(0.1, "float32")) == t.d
    ),
    "contains": lambda t: t.l.contains(0.1),
    "cast to double": lambda t: t.f.cast("float64") == 0.1,
}


@pytest.fixture
def own(tmp_path):
    """Ibis's own answer on DuckDB for an expression over `SINGLES`."""
    pq.write_table(SINGLES, tmp_path / "t.parquet")
    con = ibis.duckdb.connect()
    t = con.read_parquet(tmp_path / "t.parquet", table_name="t")
    return lambda build: con.to_pyarrow(build(t).order_by("i"))


@pytest.mark.parametrize("name", list(BESIDE_A_CONSTANT))
def test_a_float32_beside_a_constant_is_ibis_on_duckdb(name, own):
    def build(t):
        return t.select("i", x=BESIDE_A_CONSTANT[name](t))

    report = sv.verify(build(ibis.table(SINGLES.schema, name="t")).order_by("i"))
    assert report.verdict == sv.Verdict.PROVED, report.errors
    con = sv.connect()
    con.put("t", SINGLES)
    engine = "polars" if name == "contains" else "duckdb"  # a lambda has no SQL form (#348)
    assert report.run(con, engine).to_pylist() == own(build).to_pylist()


def test_a_column_of_a_double_that_ibis_types_float32_is_refused():
    """DuckDB reads `1e-05` as a DOUBLE, so the column is one until the result."""
    t = ibis.table(SINGLES.schema, name="t")
    column = t.select("i", x=ibis.greatest(t.f, ibis.literal(1e-05, "float32")))
    to_substrait_json(column)
    with pytest.raises(Unsupported, match="write the constant as a Python float"):
        to_substrait_json(column.order_by("i"))
    to_substrait_json(t.select("i", x=ibis.greatest(t.f, 1e-05)).order_by("i"))


def halves(t, first, second):
    """`x` as `first` in the rows up to 3 and as `second` in the others."""
    a, b = t.filter(t.i <= 3), t.filter(t.i > 3)
    return a.select("i", x=first(a)).union(b.select("i", x=second(b)))


@pytest.mark.parametrize(
    "build",
    [
        lambda t: t.mutate(x=t.f.fill_null(0.1)).filter(_.x == 0.1).select("i", "x"),
        lambda t: halves(t, lambda h: h.f.fill_null(0.1), lambda h: h.d),
        lambda t: halves(t, lambda h: h.f.fill_null(0.1), lambda h: h.f.nullif(0.7)),
        lambda t: halves(t, lambda h: h.f.fill_null(0.1), lambda h: h.d).filter(_.x <= 0.7),
        lambda t: t.group_by("i").aggregate(x=t.f.fill_null(0.1).max()),
        lambda t: t.filter(t.f.fill_null(0.1).isin(t.view().d)).select("i", x="f"),
    ],
    ids=["compared later", "union with a double", "union", "compared union", "max", "subquery"],
)
def test_a_filled_float32_has_ibis_rows_through_relations(build, own):
    report = sv.verify(build(ibis.table(SINGLES.schema, name="t")).order_by("i"))
    assert report.verdict == sv.Verdict.PROVED, report.errors
    con = sv.connect()
    con.put("t", SINGLES)
    assert report.run(con, "duckdb").to_pylist() == own(build).to_pylist()


def test_a_filled_float32_comes_out_as_the_float64_ibis_says(own):
    """DuckDB computes a FLOAT, and both Ibis and `Report.run` hand back the
    float64 that Ibis declares (ruling 540 R6)."""
    t = ibis.table(SINGLES.schema, name="t")
    report = sv.verify(t.select(x=t.f.fill_null(0.1)))
    assert report.output["x"].copy(nullable=True) == ibis.dtype("float64")
    con = sv.connect()
    con.put("t", SINGLES)
    for engine in ("duckdb", "polars"):
        assert report.run(con, engine).schema.field("x").type == pa.float64()
    assert own(lambda t: t.select("i", x=t.f.fill_null(0.1))).schema.field("x").type == pa.float64()


def test_sql_and_ibis_give_one_plan_for_a_float32_and_a_constant():
    t = ibis.table({"f": "float32"}, name="t")
    for build, sql in [
        (t.f <= 0.1, "f <= 0.1"),
        (t.f.between(0.1, 0.3), "f BETWEEN 0.1 AND 0.3"),
        (t.f == 1e-05, "f = 1e-05"),
        (t.f.fill_null(0.1) == 0.1, "coalesce(f, 0.1) = 0.1"),
    ]:
        lifted = sv.sql(f"SELECT f FROM t WHERE {sql}", tables={"t": t})
        assert _condition(t.filter(build)) == _condition(lifted), sql


def _condition(expr):
    """The filter condition of a plan, its functions by name, without what the
    front ends spell their own way: the output types SQL states, and the digits
    of a decimal constant (`0.1` is a DECIMAL(2, 1) in SQL) that is cast."""
    plan = json.loads(plan_json_over({}, expr, "portable"))
    names = {
        f["functionAnchor"]: f["name"] for f in (e["extensionFunction"] for e in plan["extensions"])
    }

    def plain(o):
        o.pop("outputType", None)
        o.pop("precision", None)
        if "functionReference" in o:
            o["functionReference"] = names[o["functionReference"]]
        return o

    found = re.search(r'"condition": (.*)', json.dumps(plan))
    assert found
    return json.JSONDecoder(object_hook=plain).raw_decode(found[1])[0]


NULLABLE = {"nullability": "NULLABILITY_NULLABLE"}
#: `f.cast("float64")` and `0.1`, as sverify 0.12.0 wrote them.
CAST_AND_CONSTANT = [
    {
        "value": {
            "cast": {
                "type": {"fp64": NULLABLE},
                "input": {
                    "selection": {
                        "directReference": {"structField": {"field": 0}},
                        "rootReference": {},
                    }
                },
                "failureBehavior": "FAILURE_BEHAVIOR_THROW_EXCEPTION",
            }
        }
    },
    {"value": {"literal": {"fp64": 0.1}}},
]


@pytest.mark.parametrize(
    ("build", "name"),
    [
        (lambda t: t.filter(t.f.cast("float64") > 0.1), "gt"),
        # 0.12.0's plans of the bare `f / 0.1` and `f + 0.1` (#5507).
        (lambda t: t.select(x=t.f.cast("float64") / 0.1), "divide"),
        (lambda t: t.select(x=t.f.cast("float64") + 0.1), "add"),
    ],
)
def test_a_float32_cast_to_double_has_the_plan_of_0_12(build, name):
    """A node that 0.12.0 stored resumes once the cast is written (#5483, #5507)."""
    struct = {"types": [{"fp32": NULLABLE}], "nullability": "NULLABILITY_REQUIRED"}
    schema = {"names": ["f"], "struct": struct}
    read = {"read": {"baseSchema": schema, "namedTable": {"names": ["t"]}}}
    computed = {"scalarFunction": {"functionReference": 1, "arguments": CAST_AND_CONSTANT}}
    if name == "gt":
        body = {"filter": {"input": read, "condition": computed}}
    else:
        only = {"emit": {"outputMapping": [1]}}
        body = {"project": {"common": only, "input": read, "expressions": [computed]}}
    names = ["f" if name == "gt" else "x"]
    assert json.loads(to_substrait_json(build(ibis.table({"f": "float32"}, name="t")))) == {
        "extensions": [{"extensionFunction": {"functionAnchor": 1, "name": name}}],
        "relations": [{"root": {"input": body, "names": names}}],
    }


@pytest.mark.parametrize(
    ("build", "digest"),
    [
        (
            lambda t, f: t.select("id", "ts", x=f / 0.1),
            "b8dbd14dd7540e43c8b4a5a9ab7bf6da72678d103d40938d8232427ca81328db",
        ),
        (
            lambda t, f: t.select("id", "ts", x=f + 0.1),
            "889fe2e3312118402330a92d578b0f61fa624c408f0a63cd39c6ff043ea33057",
        ),
        (
            lambda t, f: t.filter(f / 2 > 0.1),
            "dd23595f164b7e446d5bc6f620929cd8a3f85e4693d9cd46fec40c6bbe968496",
        ),
    ],
    ids=["divided", "plus", "compared"],
)
def test_a_node_0_12_stored_over_float32_arithmetic_resumes_with_the_cast(build, digest):
    """The digests sverify 0.12.0 stored for the bare `f`: a sink it wrote
    with them resumed with the cast on 2026-12-24 (#5507)."""
    t = ibis.table({"id": "int64", "ts": "int64", "f": "float32"}, name="readings")
    plan = written_plan(to_substrait_json(build(t, t.f.cast("float64"))))
    assert plan_digest(plan, ()) == digest


#: Arithmetic and comparisons that are refused, and what the message says to
#: write instead: the user's own expression with the cast in its place (#5507).
WRITTEN = {
    "divide": (lambda t: t.f / 2, '_.f.cast("float64") / 2'),
    "divide a number": (lambda t: 1 / t.f, '1 / _.f.cast("float64")'),
    "divide a column": (lambda t: t.i / t.f, '_.i / _.f.cast("float64")'),
    "floor divide": (lambda t: t.f // 0.1, '_.f.cast("float64") // 0.1'),
    "add": (lambda t: t.f + 0.1, '_.f.cast("float64") + 0.1'),
    "two steps": (lambda t: (t.f - 0.1) * 2, '(_.f.cast("float64") - 0.1) * 2'),
    "remainder": (lambda t: t.f % 0.1, '_.f.cast("float64") % 0.1'),
    "filled": (lambda t: t.f.fill_null(0.7) + 0, '_.f.cast("float64").fill_null(0.7) + 0'),
    "a method's name": (lambda t: t["count"] * 0.1, "_['count'].cast(\"float64\") * 0.1"),
    "compared": (lambda t: t.f > t.i * 0.1, '_.f.cast("float64") > (_.i * 0.1)'),
    "a float32 constant": (
        lambda t: t.f + ibis.literal(0.5, "float32"),
        '_.f.cast("float64") + 0.5',
    ),
    "an integer column": (lambda t: t.f == t.i, '_.f.cast("float64") == _.i'),
}


@pytest.mark.parametrize(
    ("build", "text"),
    [
        (lambda t: t.f.sum(), '_.f.cast("float64").sum()'),
        (lambda t: t.f.mean(), '_.f.cast("float64").mean()'),
        (lambda t: t.f.fill_null(0.0).sum(), '_.f.cast("float64").fill_null(0.0).sum()'),
        (lambda t: t.f.fill_null(0).sum(), '_.f.cast("float64").fill_null(0).sum()'),
        (lambda t: (t.f / 2).sum(), '(_.f.cast("float64") / 2).sum()'),
        (lambda t: t.f.std(), '_.f.cast("float64").std()'),
    ],
)
def test_a_refused_statistic_shows_the_cast_and_it_runs(build, text):
    t = ibis.table(SINGLES.schema, name="t")
    with pytest.raises(Unsupported, match=r"fp32") as refused:
        to_substrait_json(t.aggregate(x=build(t)))
    assert f"write `{text}`" in str(refused.value)
    shown = eval(text, {"_": _})  # noqa: S307 - the text above
    con = sv.connect()
    con.put("t", SINGLES)
    report = sv.verify(t.aggregate(x=shown), on_inferred="ignore")
    assert report.run(con, "duckdb", unverified=True).num_rows == 1


@pytest.mark.parametrize("name", list(WRITTEN))
def test_a_refusal_shows_the_expression_with_the_cast_and_it_runs(name, tmp_path):
    build, text = WRITTEN[name]
    data = SINGLES.append_column("count", SINGLES["f"])
    t = ibis.table(data.schema, name="t")
    with pytest.raises(Unsupported, match=r"FLOAT \(fp32\)") as refused:
        to_substrait_json(t.select(x=build(t)))
    assert f"write `{text}`" in str(refused.value)
    shown = eval(text, {"_": _})  # noqa: S307 - the text above
    con = sv.connect()
    con.put("t", data)
    got = sv.verify(t.select("i", x=shown).order_by("i"), on_inferred="ignore")
    pq.write_table(data, tmp_path / "t.parquet")
    native = ibis.duckdb.connect()
    own = native.read_parquet(tmp_path / "t.parquet", table_name="t")
    want = native.to_pyarrow(own.select("i", x=shown).order_by("i"))
    assert got.run(con, "duckdb", unverified=True).to_pylist() == want.to_pylist()


@pytest.mark.parametrize(
    "column",
    [
        lambda t: ibis.greatest(t.f, t.g),
        lambda t: t.f.nullif(t.g),
    ],
)
def test_no_cast_is_shown_around_a_computed_float32(column):
    """DuckDB's SQL loses the cast of a `greatest` (#5572): only a table's own
    column is shown with one, also below a rename."""
    t = ibis.table({"f": "float32", "g": "float32"}, name="t")
    with pytest.raises(Unsupported, match="cast the float32 column itself") as refused:
        to_substrait_json(t.mutate(m=column(t)).select(x=_.m / 2))
    assert "_.m.cast" not in str(refused.value)
    with pytest.raises(Unsupported, match=r'_\.m\.cast\("float64"\) / 2'):
        to_substrait_json(t.select(m=t.f).filter(_.m > 0).select(x=_.m / 2))


SINGLE_TENTH: Any = ibis.literal(0.1, "float32")

#: Arithmetic with a float32 constant that Ibis types float32, and DuckDB does not.
DECLARED = {
    "an integer times 0.1": (lambda t: SINGLE_TENTH * t.i, "0.1 * _.i"),
    "an integer times 1": (lambda t: ibis.literal(1.0, "float32") * t.i, "1.0 * _.i"),
    "remainder": (lambda t: t.i % SINGLE_TENTH, "_.i % 0.1"),
    "an exponent": (
        lambda t: t.f + ibis.literal(1e-05, "float32"),
        '_.f.cast("float64") + 1e-05',
    ),
    "two constants": (lambda t: SINGLE_TENTH + ibis.literal(0.2, "float32"), "0.1 + 0.2"),
}


@pytest.mark.parametrize("name", list(DECLARED))
def test_arithmetic_that_only_ibis_calls_a_float32_is_refused(name):
    """DuckDB computes these in DECIMAL or DOUBLE, and Ibis returns a float32."""
    build, text = DECLARED[name]
    t = ibis.table(SINGLES.schema, name="t")
    assert build(t).type().is_float32()
    with pytest.raises(Unsupported, match="with a float32 constant") as refused:
        to_substrait_json(t.select(x=build(t)))
    assert f"write `{text}`" in str(refused.value)
    to_substrait_json(t.select(x=eval(text, {"_": _})))  # noqa: S307 - the text above


def test_arithmetic_with_a_float32_constant_says_how_to_write_it():
    t = ibis.table(SINGLES.schema, name="t")
    with pytest.raises(Unsupported, match="write the constant as a Python float"):
        to_substrait_json(t.select(x=SINGLE_TENTH * t.i.abs()))


def test_a_clip_to_a_float32_that_duckdb_reads_as_a_double_is_refused():
    t = ibis.table({"f": "float32"}, name="t")
    with pytest.raises(Unsupported, match=r"clip\(\) of a float32 column to a float64 bound"):
        to_substrait_json(t.select(x=t.f.clip(lower=ibis.literal(1e-05, "float32"))))


def test_a_decimal_cast_to_float32_is_refused():
    """#4440: the cast of a decimal column to float32 was read as one to a
    double, so `DECIMAL(9, 0)` 16777219 stayed 16777219.0, which float32 does
    not hold (it rounds to 16777220)."""
    t = ibis.table({"c": "decimal(9, 0)"}, name="t")
    with pytest.raises(Unsupported, match=r"FLOAT \(fp32\)"):
        sv.verify(t.select(x=t.c.cast("float32")))


#: Constants each engine must hold bit for bit (ruling 186 P4).
CONSTANTS = [
    0.1,
    16777216.0,
    3.4028234663852886e38,  # the largest single
    1.401298464324817e-45,  # the smallest subnormal
    123.456789,  # nine digits
    -0.0,
    math.nan,
    math.inf,
]


def single_bits(x: float) -> int:
    return struct.unpack("<I", struct.pack("<f", x))[0]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("v", CONSTANTS, ids=repr)
def test_a_float32_constant_is_exact_on_every_engine(engine, v):
    report = sv.verify(T.select(x=ibis.literal(v, "float32")).limit(1))
    assert report.issues == [], report.issues
    got = run(report, engine)
    assert got.type == pa.float32()
    (x,) = got.to_pylist()
    if math.isnan(v):
        assert math.isnan(x)
    else:
        assert single_bits(x) == single_bits(v)


def test_preconditions_on_float32_are_read():
    """The condition sverify infers for `sqrt(f)` is SQL on a float32 column,
    which the SQL lift reads."""
    report = sv.verify(T.select(x=T.f.sqrt()))
    assert report.issues == [], report.issues
    assert report.requires == {"t": ["_.f.isnull() | (_.f >= 0.0)"]}


TABLES = {"t": {"f": "float32", "i": "int64"}}


@pytest.mark.parametrize(
    "sql",
    [
        # DuckDB brings a REAL and a decimal to a REAL: `0.3::REAL = 0.3`.
        "SELECT f FROM t WHERE f = 0.3",
        "SELECT f FROM t WHERE f >= 0.1",
        "SELECT f FROM t WHERE f > 1",
        # A REAL and a DOUBLE to a DOUBLE: `0.3::REAL <> 0.3::DOUBLE`.
        "SELECT f FROM t WHERE f = 0.3::DOUBLE",
        "SELECT max(f) AS f FROM t",
    ],
)
def test_sql_on_float32_is_duckdbs(sql):
    report = sv.verify(sql, tables=TABLES)
    assert report.issues == [], report.issues
    native = duckdb.connect()
    native.register("t", DATA)
    expected = [row[0] for row in native.execute(sql).fetchall()]
    con = sv.connect()
    con.put("t", DATA)
    assert report.run(con, "duckdb").column("f").to_pylist() == expected


def test_sql_comparing_float32_with_an_integer_column_is_refused():
    """DuckDB casts the integer to REAL, which rounds (#417)."""
    with pytest.raises(Unsupported, match=r"FLOAT \(fp32\)"):
        sv.verify("SELECT f FROM t WHERE f > i", tables=TABLES)


@pytest.mark.parametrize(
    "sql",
    [
        # Past 2^53 an integer goes through a double first: two roundings.
        "SELECT f FROM t WHERE f = 9007199254740993",
        # Just above the midpoint between the singles 1 and 1 + 2^-23: its nearest
        # double is the midpoint, which rounds to 1, where DuckDB gives 1 + 2^-23.
        "SELECT f FROM t WHERE f = 1.00000005960464477539062500001",
    ],
)
def test_a_constant_that_would_round_twice_is_refused(sql):
    """Ruling 186 P3: the folded constant is DuckDB's, rounded once."""
    with pytest.raises(Unsupported, match="round twice"):
        sv.verify(sql, tables=TABLES)


#: Its double is the midpoint between two singles, and its decimal isn't.
MIDPOINT = 1.0000000596046448


@pytest.mark.parametrize(
    "build",
    [
        lambda f: f == MIDPOINT,
        lambda f: f == ibis.literal(MIDPOINT).cast("float32"),
        lambda f: f.nullif(ibis.literal(MIDPOINT, "float32")),
        lambda f: f.fill_null(MIDPOINT),
        lambda f: ibis.greatest(f, ibis.literal(MIDPOINT, "float32")),
    ],
    ids=["compared", "cast", "nullif", "filled", "greatest"],
)
def test_an_ibis_constant_that_would_round_twice_is_refused(build):
    """DuckDB rounds the decimal that Ibis writes, once (#5507)."""
    with pytest.raises(Unsupported, match="round twice"):
        sv.verify(T.select(x=build(T.f)))


def test_an_integer_constant_rounds_to_float32_as_duckdb():
    """`16777217` next to a REAL is the REAL 16777216 (duckdb-coerce-real)."""
    data = pa.table({"f": pa.array([16777216.0], pa.float32()), "i": [1]})
    report = sv.verify("SELECT f FROM t WHERE f = 16777217", tables=TABLES)
    con = sv.connect()
    con.put("t", data)
    assert report.run(con, "duckdb").column("f").to_pylist() == [16777216.0]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_negative_zero_constant_meets_zero_at_a_key(engine):
    """A `-0.0` constant stays `-0.0` (ruling 186 P4, D31), and a key compares
    it equal to `0.0`: one group, and every row joins."""
    zero = ibis.literal(0.0)
    flip = ibis.ifelse(T.i % 2 == 0, ibis.literal(-0.0), zero)
    grouped = sv.verify(T.mutate(k=flip).group_by("k").agg(x=T.i.count()))
    assert grouped.issues == [], grouped.issues
    assert run(grouped, engine).to_pylist() == [5]
    left = T.select(k=ibis.literal(-0.0), a=T.i)
    right = T.select(k=zero, b=T.i)
    joined = sv.verify(left.join(right, "k").select(x=_.a))
    assert joined.issues == [], joined.issues
    assert len(run(joined, engine)) == 25


@pytest.mark.parametrize("engine", PROFILED)
def test_a_float32_cast_to_an_integer_truncates_on_every_engine(engine):
    """The reference truncates (R9), and the written plan does too, where
    DuckDB's own cast rounds 0.55 to 1 (#2152)."""
    t = ibis.table({"f": "!float32"}, name="t")
    report = sv.verify(t.select(x=t.f.cast("int8")), requires=["f > -100 AND f < 100"])
    assert report.verdict == "proved", report.issues
    if engine == "spark":
        from spark_session import session

        session()
    con = sv.connect()
    con.put("t", pa.table({"f": pa.array([0.55, 1.5, -1.5, 99.9], pa.float32())}))
    assert report.run(con, engine).column("x").to_pylist() == [0, 1, -1, 99]


#: One step of a pipeline that reads its last column twice.
TWICE = {
    "sum": lambda v: v + v,
    "coalesce": lambda v: ibis.coalesce(v, v + 1),
    "ifelse": lambda v: ibis.ifelse(v > 0, v, -v),
}


@pytest.mark.parametrize("name", TWICE)
def test_a_long_pipeline_beside_a_float32_is_written(name):
    """Following a column to its definition does not double the work at each
    step, nor recurse through the whole pipeline: 40 steps would not end, and
    120 stopped at Python's recursion limit, also below a union."""
    t = ibis.table({"f": "float32", "d": "float64"}, name="t")
    x = t.mutate(v=t.d)
    for _step in range(150):
        x = x.mutate(v=TWICE[name](x.v))
    to_substrait_json(x.filter(x.f > x.v))
    to_substrait_json(x.union(x.mutate(v=x.v + 1)))


C32 = ibis.literal(0.1, "float32")


#: Columns whose FLOAT comes from a constant (#6122).
CONSTANT_COLUMNS = {
    "constant": lambda t: t.select(v=C32),
    "ifelse NULL": lambda t: t.select(v=ibis.ifelse(t.i < 3, C32, ibis.null("float32"))),
    "union": lambda t: t.select(v=C32).union(t.select(v="f")),
    "union, constant last": lambda t: t.select(v="f").union(t.select(v=C32)),
    "union, NULL first": lambda t: t.select(v=ibis.null("float32")).union(t.select(v="f")),
    "difference": lambda t: t.select(v=C32).difference(t.select(v="f")),
    "max": lambda t: t.mutate(w=C32).aggregate(v=ibis._.w.max()),
    "after a DOUBLE of its value": lambda t: (
        t.select(v=ibis.literal(0.5), i="i")
        .join(t.select(v=ibis.literal(0.5, "float32"), i="i"), "i")
        .select(v="v_right")
    ),
    "grouping key": lambda t: t.group_by(v=C32).aggregate(n=t.i.max()),
    "beside a window": lambda t: t.select(v=C32, n=ibis.row_number().over(order_by=[t.i, t.d])),
}


@pytest.mark.parametrize("column", CONSTANT_COLUMNS)
def test_arithmetic_on_a_float32_constants_column_is_refused(column):
    u = CONSTANT_COLUMNS[column](T)
    u = u.filter(u.v.between(-1e4, 1e4))
    checker = r"FLOAT \(fp32\)"
    # The Ibis producer follows a constant beside a window function and refuses its arithmetic
    # itself; the checker refuses the rest.
    producer = "with a float32 constant" if column == "beside a window" else checker
    for use in (u.v * u.v, (u.v * u.v).cast("float64")):
        with pytest.raises(Unsupported, match=producer):
            sv.verify(u.select(x=use))
    for use in (u.v / 3, u.v**u.v, u.v.round(2)):
        with pytest.raises(Unsupported, match=checker):
            sv.verify(u.select(x=use))
    for use in (u.v.sum(), u.v.median(), u.v.quantile(0.25)):
        with pytest.raises(Unsupported, match=r"FLOAT \(fp32\)"):
            sv.verify(u.aggregate(x=use))


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("column", ["constant", "max"])
def test_a_float32_constants_column_cast_to_double_is_computed(column, engine):
    u = CONSTANT_COLUMNS[column](T).mutate(w=_.v.cast("float64"))
    got = run(sv.verify(u.select(x=u.w * u.w)), engine).to_pylist()
    assert got == [0.10000000149011612**2] * (1 if column == "max" else 5)


def test_a_float64_beside_a_constant_or_null_stays_accepted():
    """Only a FLOAT input makes the column one, also in a table with a FLOAT."""
    d = T.select(v="d", f="f")
    for first in (ibis.literal(0.5), ibis.null("float64")):
        u = T.select(v=first, f="f").union(d)
        u = u.filter(u.v.between(-1e4, 1e4))
        assert sv.verify(u.select("f", x=u.v.round(2))).verdict.startswith("proved")


def _picked(type_):
    return ibis.ifelse(_.i < 3, ibis.literal(0.1, type_), ibis.literal(0.3, type_))


@pytest.mark.parametrize("type_", ["float32", "float64"])
@pytest.mark.parametrize(
    "column",
    [
        lambda v: T.group_by("i").aggregate(v=v.max()),
        lambda v: T.group_by(v=v).aggregate(i=_.i.max()),
        lambda v: T.select("i", v=v.max().over(group_by="i")),
    ],
    ids=["argument", "grouping key", "window"],
)
def test_a_case_of_constants_is_a_double_in_keys_and_arguments(column, type_):
    """Ibis writes the constants without their type, so DuckDB has no FLOAT here (#5531)."""
    u = column(_picked(type_)).join(T.select("f"), True)
    assert sv.verify(u.select("f", x=u.v.round(2))).verdict.startswith("proved")


@pytest.mark.parametrize("over", ["", " OVER (PARTITION BY i)"])
def test_an_aggregate_of_a_constant_has_its_type(over):
    """In SQL, since Ibis has no aggregate of a constant (#6122)."""
    values = (
        "SELECT f, v::DECIMAL(9, 2) AS x FROM t CROSS JOIN (SELECT max(0.1::{}){} AS v FROM t) u"
    )
    tables = {"t": T.schema()}
    with pytest.raises(Unsupported, match=r"FLOAT \(fp32\)"):
        sv.verify(values.format("FLOAT", over), tables=tables)
    report = sv.verify(values.format("DOUBLE", over), tables=tables)
    assert report.verdict.startswith("proved")
