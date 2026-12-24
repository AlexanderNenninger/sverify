"""float32 (REAL) columns and constants (#1908): sverify reads them, compares,
orders, groups and passes them through, and casts them to double; arithmetic on
them rounds to 32 bits, which the model does not have yet (#417), so it is
refused with the step named. A run returns float32 where `Report.output` says
float32, on every engine."""

import json
import math
import re
import struct

import duckdb
import ibis
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify._unsupported import Unsupported
from sverify.engine import plan_json_over
from sverify.ibis_substrait import to_substrait_json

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


#: What DuckDB computes at FLOAT from a float32, and sverify in double: the
#: row of 0.7, sverify's and then Ibis's on DuckDB (#5507).
IN_DOUBLE = {
    "plus a constant": (lambda t: t.f + 0.1, 0.799999988079071, 0.800000011920929),
    "divided": (lambda t: t.f / 0.1, 6.9999998807907104, 7.0),
    "divided and compared": (lambda t: t.f / 0.1 >= 7, False, True),
    "a constant filled in, compared": (lambda t: t.f.fill_null(0.1) >= 0.7, False, True),
}


@pytest.mark.parametrize("name", list(IN_DOUBLE))
def test_arithmetic_on_a_float32_and_a_constant_is_in_double(name, own):
    build, ours, ibis_s = IN_DOUBLE[name]
    report = sv.verify(build(ibis.table(SINGLES.schema, name="t")).name("x").as_table())
    con = sv.connect()
    con.put("t", SINGLES)
    assert report.run(con, "duckdb").column("x").to_pylist()[3] == ours
    assert own(lambda t: t.select("i", x=build(t))).column("x").to_pylist()[3] == ibis_s


def test_sql_and_ibis_give_one_plan_for_a_float32_and_a_constant():
    t = ibis.table({"f": "float32"}, name="t")
    for build, sql in [
        (t.f <= 0.1, "f <= 0.1"),
        (t.f.between(0.1, 0.3), "f BETWEEN 0.1 AND 0.3"),
        (t.f == 1e-05, "f = 1e-05"),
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


def test_a_float32_cast_to_double_has_the_plan_of_0_12():
    """The plan sverify 0.12.0 wrote for `f.cast("float64") > 0.1`: a node
    stored with the cast resumes (#5483)."""
    nullable = {"nullability": "NULLABILITY_NULLABLE"}
    f = {"directReference": {"structField": {"field": 0}}, "rootReference": {}}
    cast = {
        "type": {"fp64": nullable},
        "input": {"selection": f},
        "failureBehavior": "FAILURE_BEHAVIOR_THROW_EXCEPTION",
    }
    read = {
        "baseSchema": {
            "names": ["f"],
            "struct": {"types": [{"fp32": nullable}], "nullability": "NULLABILITY_REQUIRED"},
        },
        "namedTable": {"names": ["t"]},
    }
    arguments = [{"value": {"cast": cast}}, {"value": {"literal": {"fp64": 0.1}}}]
    condition = {"scalarFunction": {"functionReference": 1, "arguments": arguments}}
    t = ibis.table({"f": "float32"}, name="t")
    assert json.loads(to_substrait_json(t.filter(t.f.cast("float64") > 0.1))) == {
        "extensions": [{"extensionFunction": {"functionAnchor": 1, "name": "gt"}}],
        "relations": [
            {
                "root": {
                    "input": {"filter": {"input": {"read": read}, "condition": condition}},
                    "names": ["f"],
                }
            }
        ],
    }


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
