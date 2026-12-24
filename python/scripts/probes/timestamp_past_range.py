"""A timestamp moved outside 0001 to 9999, and its date, on each engine (D32, ruling 448).

The model: a timestamp plus or minus an interval, or a count of microseconds,
is the sum of the microseconds, and raises only when the sum leaves 64 bits;
the date of a timestamp is that count divided by 86,400,000,000, rounding
down. This probe asks each engine for the sum and for its date, in the forms
sverify writes, on results just outside the range, far outside it, at the
ends of the 64-bit range and one past them. It reads every value back
through Arrow as a count (microseconds, days), never as text.

That model is the reference before D82. D82 has the reference raise as well
where a sum would be 2^63 - 1, -(2^63 - 1) or -2^63 and where the count
-2^63 is subtracted (#4215), so at those cases this probe's `sum_ok` and
`day_ok` read against the earlier model.

    python python/scripts/probes/timestamp_past_range.py duckdb
    python python/scripts/probes/timestamp_past_range.py polars
    python python/scripts/probes/timestamp_past_range.py spark
    python python/scripts/probes/timestamp_past_range.py plan

`duckdb` and `spark` take each form's SQL from the dialect's own hooks
(`interval_lit`, `time_add_interval`, `time_sub_interval`, `time_add_micros`,
`to_date`). `polars` writes the translator's arithmetic (`wide`, `narrow` and
the `toDate` cast of `sverify_polars/engine.py`) and runs it on the streaming
and the in-memory engine. `spark` runs each query on the folded path and on
the codegen path, on sverify's own session. `plan` verifies one plan and runs
it on each engine named after it (default: all three), against the reference
evaluator's rows; it needs the checker.

Prints one `ROW` line per case and form, then a `SUMMARY` line per engine and
path. Add `--differing` to print only the rows that differ from the model.
Run it with the engine's package installed; Spark on homelab.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

DAY = 86_400_000_000
MIN, MAX = -(2**63), 2**63 - 1
#: The reference's timestamps: 0001-01-01 00:00:00 and the last microsecond of 9999.
FIRST, LAST = -62135596800000000, 253402300799999999
#: 290309-12-22 BC 00:00:00, the first timestamp DuckDB's own tests name. Its
#: arithmetic goes on below it: `duckdb` finds the first and the last count it
#: gives back by bisection (`BOUND` lines). `MAX` is its `infinity` and
#: `MIN + 1` its `-infinity`.
DUCK_FIRST = -9223372022400000000
RAISE = "raise"

Outcome = int | str


def days_from_civil(y: int, m: int, d: int) -> int:
    """Days since 1970-01-01 of a proleptic Gregorian date, for any year."""
    y -= m <= 2
    era = y // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def at(y: int, m: int, d: int, tod: int = 0) -> int:
    return days_from_civil(y, m, d) * DAY + tod


#: 12:34:56.789012, so that a date has to round down past a time of day.
TOD = ((12 * 60 + 34) * 60 + 56) * 1_000_000 + 789012

#: Each result the probe asks for: a label and the count of microseconds.
TARGETS: list[tuple[str, int]] = [
    # Inside the range, as a control.
    ("1970-01-01 00:00:00", 0),
    ("1969-12-31 23:59:59.999999", -1),
    ("the last microsecond of 9999", LAST),
    ("0001-01-01 00:00:00", FIRST),
    # T1, just outside.
    ("9999's last microsecond + 1 us", LAST + 1),
    ("9999's last microsecond + 1 day", LAST + DAY),
    ("0001-01-01 - 1 us", FIRST - 1),
    ("0001-01-01 - 1 day", FIRST - DAY),
    # T2, far out.
    ("12736-06-15 12:34:56.789012", at(12736, 6, 15, TOD)),
    ("-0044-03-15 12:34:56.789012", at(-44, 3, 15, TOD)),
    ("262142-12-31 12:34:56.789012", at(262142, 12, 31, TOD)),
    ("262143-06-15 12:34:56.789012", at(262143, 6, 15, TOD)),
    ("262144-01-01 00:00:00", at(262144, 1, 1)),
    ("-262143-01-01 12:34:56.789012", at(-262143, 1, 1, TOD)),
    ("-262144-06-15 12:34:56.789012", at(-262144, 6, 15, TOD)),
    ("-262145-12-31 23:59:59.999999", at(-262145, 12, 31, DAY - 1)),
    ("-290308-12-22 00:00:00", DUCK_FIRST),
    ("-290308-12-22 00:00:00 - 1 us", DUCK_FIRST - 1),
    ("2^63 - 2", MAX - 1),
    ("2^63 - 1", MAX),
    ("-2^63", MIN),
    ("-2^63 + 1", MIN + 1),
    ("-2^63 + 2", MIN + 2),
    # One past 64 bits: the model raises.
    ("2^63", MAX + 1),
    ("-2^63 - 1", MIN - 1),
    ("2^63 - 1 + 1 day", MAX + DAY),
    ("-2^63 - 1 day", MIN - DAY),
    ("-290308-12-22 00:00:00 - 1 day", DUCK_FIRST - DAY),
]


@dataclass(frozen=True)
class Case:
    label: str
    form: str
    """`lit+`, `lit-`: plus or minus an interval literal. `col+`, `col-`: plus
    or minus a count of microseconds from a column."""
    ts: int
    """The timestamp the row holds, inside 0001 to 9999."""
    delta: int
    """The literal's microseconds, or the column's count."""

    @property
    def sub(self) -> bool:
        return self.form.endswith("-")

    @property
    def total(self) -> Outcome:
        s = self.ts - self.delta if self.sub else self.ts + self.delta
        return s if MIN <= s <= MAX else RAISE

    @property
    def day(self) -> Outcome:
        s = self.total
        return s // DAY if isinstance(s, int) else RAISE

    def table(self) -> pa.Table:
        return pa.table(
            {
                "ts": pa.array([self.ts], pa.timestamp("us")),
                "us": pa.array([self.delta], pa.int64()),
            }
        )


def cases() -> Iterator[Case]:
    for label, x in TARGETS:
        # The row's timestamp is the end of the range the result leaves.
        ts = LAST if x > LAST else FIRST if x < FIRST else 0
        d = x - ts
        for form, delta in (("lit+", d), ("lit-", -d), ("col+", d), ("col-", -d)):
            assert MIN < delta <= MAX, (label, form, delta)
            yield Case(label, form, ts, delta)
    # A count of -2^63, which has no negation in 64 bits: the model subtracts it.
    yield Case("1969-12-31 23:59:59.999999 minus the count -2^63 (2^63 - 1)", "col-", -1, MIN)
    yield Case("1970-01-01 minus the count -2^63 (2^63)", "col-", 0, MIN)
    yield Case("9999's last microsecond plus the count -2^63", "col+", LAST, MIN)


def failed(e: BaseException) -> str:
    """An engine's error, as its class and the start of its message."""
    condition = getattr(e, "getCondition", lambda: None)()
    text = " ".join(str(e).split())
    return f"{RAISE}: {type(e).__name__}{f' {condition}' if condition else ''}: {text[:110]}"


def attempt(run: Callable[..., Outcome], *args: Any) -> Outcome:
    try:
        return run(*args)
    except KeyboardInterrupt:
        raise
    except BaseException as e:  # Polars panics with a BaseException
        return failed(e)


def count(table: pa.Table, column: str = "x") -> Outcome:
    """A one-row result's value as a count: microseconds of a timestamp, days
    of a date. Read from the Arrow buffer, with no calendar in between."""
    c = table.column(column)
    target = pa.int64() if pa.types.is_timestamp(c.type) else pa.int32()
    assert pa.types.is_timestamp(c.type) or pa.types.is_date32(c.type), c.type
    assert not pa.types.is_timestamp(c.type) or c.type.unit == "us", c.type
    (v,) = c.cast(target).to_pylist()
    return "NULL" if v is None else v


def same(model: Outcome, got: Outcome) -> bool:
    if model == RAISE:
        return isinstance(got, str) and got.startswith(RAISE)
    return got == model


@dataclass
class Tally:
    name: str
    differing: bool
    rows: int = 0
    raises: int = 0
    sums: int = 0
    days: int = 0
    raised: int = 0

    def row(self, c: Case, total: Outcome, day: Outcome) -> None:
        ok_sum, ok_day = same(c.total, total), same(c.day, day)
        self.rows += 1
        if c.total == RAISE:
            self.raises += 1
            self.raised += ok_sum and ok_day
        else:
            self.sums += ok_sum
            self.days += ok_day
        if self.differing and ok_sum and ok_day:
            return
        print(
            "ROW",
            json.dumps(
                {
                    "engine": self.name,
                    "result": c.label,
                    "form": c.form,
                    "ts": c.ts,
                    "delta": c.delta,
                    "model_sum": c.total,
                    "sum": total,
                    "sum_ok": ok_sum,
                    "model_day": c.day,
                    "day": day,
                    "day_ok": ok_day,
                }
            ),
            flush=True,
        )

    def summary(self) -> None:
        values = self.rows - self.raises
        print(
            f"SUMMARY {self.name}: {self.rows} cases. Where the model has a value ({values}): "
            f"the sum as the model's on {self.sums}, the day on {self.days}. Where the model "
            f"raises ({self.raises}): raised on {self.raised}",
            flush=True,
        )


def sql_forms(dialect: Any, c: Case) -> str:
    """The SQL of a case's sum, from the dialect's own hooks."""
    match c.form:
        case "lit+":
            return dialect.time_add_interval("ts", dialect.interval_lit(c.delta))
        case "lit-":
            return dialect.time_sub_interval("ts", dialect.interval_lit(c.delta))
        case _:
            return dialect.time_add_micros("ts", "us", c.sub)


def run_duckdb(differing: bool) -> None:
    import duckdb

    from sverify_duckdb.dialect import DUCKDB

    con = duckdb.connect()
    print(f"VERSION duckdb {duckdb.__version__}", flush=True)

    def total(expr: str) -> Outcome:
        out = con.sql(f"SELECT x, isinf(x) AS inf FROM (SELECT {expr} AS x FROM t)")
        table = out.to_arrow_table()
        (inf,) = table.column("inf").to_pylist()
        v = count(table)
        return f"{'-' if isinstance(v, int) and v < 0 else ''}infinity ({v})" if inf else v

    def finite(us: int) -> bool:
        con.register("t", Case("", "col+", 0, us).table())
        return attempt(total, DUCKDB.time_add_micros("ts", "us", False)) == us

    # DuckDB's first and last finite timestamp: the ends of the counts that
    # 1970-01-01 plus the count gives back.
    lo, hi = MIN + 1, 0
    while lo < hi:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if finite(mid) else (mid + 1, hi)
    print(f"BOUND duckdb first finite timestamp: {lo}; one below is finite: {finite(lo - 1)}")
    lo, hi = 0, MAX
    while lo < hi:
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if finite(mid) else (lo, mid - 1)
    print(f"BOUND duckdb last finite timestamp: {lo}; one above is finite: "
          f"{lo < MAX and finite(lo + 1)}", flush=True)  # fmt: skip

    tally = Tally("duckdb", differing)
    for c in cases():
        con.register("t", c.table())
        expr = sql_forms(DUCKDB, c)
        date = DUCKDB.to_date(expr)
        tally.row(c, attempt(total, expr), attempt(total, date))
    tally.summary()


def run_spark(differing: bool, limit: int | None) -> None:
    import pyspark

    from sverify_spark import engine as spark_engine
    from sverify_spark.dialect import SPARK

    excluded = (
        "org.apache.spark.sql.catalyst.optimizer.ConvertToLocalRelation,"
        "org.apache.spark.sql.catalyst.optimizer.ConstantFolding"
    )
    spark = spark_engine.session()
    print(f"VERSION spark {spark.version} (pyspark {pyspark.__version__})", flush=True)
    todo = list(cases())[:limit]

    def read(expr: str) -> Outcome:
        return count(spark.sql(f"SELECT {expr} AS x FROM t").toArrow())

    for path in ("folded", "codegen"):
        # Folded: the optimizer evaluates the projection over the driver's
        # rows. Codegen: with the two rules excluded it runs as a job.
        spark.conf.set("spark.sql.optimizer.excludedRules", excluded if path == "codegen" else "")
        tally = Tally(f"spark {path}", differing)
        for c in todo:
            spark.createDataFrame(c.table()).createOrReplaceTempView("t")
            expr = sql_forms(SPARK, c)
            date = SPARK.to_date(expr)
            tally.row(c, attempt(read, expr), attempt(read, date))
        tally.summary()
    spark.conf.set("spark.sql.optimizer.excludedRules", "")


def run_polars(differing: bool) -> None:
    import polars as pl

    us, interval = pl.Datetime("us"), pl.Duration("us")
    print(f"VERSION polars {pl.__version__}", flush=True)

    def moved(c: Case) -> tuple[pl.Expr, pl.Expr]:
        """`Translator`'s add and subtract of a timestamp (`wide`, `narrow`):
        the sum in 128 bits, NULL and an overflow issue outside 64 bits."""
        delta = pl.lit(c.delta, pl.Int64).cast(interval) if c.form[:3] == "lit" else pl.col("us")
        a = pl.col("ts").to_physical().cast(pl.Int128)
        b = delta.to_physical().cast(pl.Int128)
        w = a - b if c.sub else a + b
        outside = (w < MIN) | (w > MAX)
        return pl.when(outside).then(None).otherwise(w).cast(pl.Int64).cast(us), outside

    def to_date(x: pl.Expr) -> pl.Expr:
        """`UnFn.toDate` as the translator's cast writes it."""
        return (x.dt.epoch("us") // DAY).cast(pl.Int32).cast(pl.Date)

    for engine in ("streaming", "in-memory"):
        tally = Tally(f"polars {engine}", differing)

        def read(frame: pl.LazyFrame, engine: str = engine) -> Outcome:
            table = frame.collect(engine=engine).to_arrow()  # type: ignore[arg-type]
            if table.column("outside").to_pylist() == [True]:
                v = count(table)
                return f"{RAISE}: the overflow issue is set" + ("" if v == "NULL" else f"; {v}")
            return count(table)

        for c in cases():
            frame = pl.DataFrame(pl.from_arrow(c.table())).lazy()
            x, outside = moved(c)
            total = attempt(read, frame.select(x=x, outside=outside))
            day = attempt(read, frame.select(x=to_date(x), outside=outside))
            tally.row(c, total, day)
        tally.summary()


def run_plan(engines: list[str]) -> None:
    """T6: one plan through sverify, verified and run on each engine, against
    the reference evaluator's rows."""
    import ibis

    import sverify as sv
    from sverify._lean_eval import inline_tables, lean_values
    from sverify.engine import connect
    from sverify.ibis_substrait import to_substrait

    stamps = [LAST, LAST - DAY + 1, FIRST, FIRST + DAY - 1, 0, -1, at(2024, 2, 29, TOD), None]
    rows = [(i, ts) for i, ts in enumerate(stamps)]
    table = pa.table(
        {
            "id": pa.array([i for i, _ in rows], pa.int64()),
            "ts": pa.array([ts for _, ts in rows], pa.timestamp("us")),
        }
    )
    steps = {
        "plus_us": ibis.interval(microseconds=1),
        "plus_day": ibis.interval(days=1),
        "plus_far": ibis.interval(days=1_000_000),
        "minus_us": ibis.interval(microseconds=1),
        "minus_day": ibis.interval(days=1),
        "minus_far": ibis.interval(days=1_000_000),
    }
    deltas = {"us": 1, "day": DAY, "far": 1_000_000 * DAY}

    def build(t: Any) -> Any:
        moved = {
            name: t.ts + step if name.startswith("plus") else t.ts - step
            for name, step in steps.items()
        }
        dates = {f"{name}_date": x.date() for name, x in moved.items()}
        return t.select(id=t.id, **moved, **dates).order_by("id")

    def model(ts: int | None) -> tuple:
        if ts is None:
            return (None,) * (2 * len(steps))
        sums = [ts + deltas[n.split("_")[1]] * (1 if n.startswith("plus") else -1) for n in steps]
        return (*sums, *(s // DAY for s in sums))

    want = [(i, *model(ts)) for i, ts in rows]
    con = connect("duckdb")
    con.put("t", table)
    expr = build(con.table("t"))
    report = sv.verify(expr, on_inferred="ignore")
    print(
        f"PLAN verified: {len(report.errors)} errors, "
        f"{len([i for i in report.issues if not i.error])} other issues",
        flush=True,
    )
    lean = lean_values(json.dumps(inline_tables(to_substrait(expr), {"t": rows})))
    print(f"PLAN reference evaluator: {len(lean)} rows; as the model's: "
          f"{[tuple(r) for r in lean] == want}", flush=True)  # fmt: skip
    if [tuple(r) for r in lean] != want:
        print("PLAN reference rows:", lean, flush=True)
    for engine in engines:

        def run(engine: str = engine) -> list[tuple]:
            out = report.run(con, engine).sort_by("id")
            columns = [
                c.cast(pa.int64() if pa.types.is_timestamp(c.type) else pa.int32())
                if pa.types.is_timestamp(c.type) or pa.types.is_date(c.type)
                else c
                for c in out.columns
            ]
            return [
                tuple(r.values()) for r in pa.table(columns, names=out.column_names).to_pylist()
            ]

        try:
            got: list[tuple] | str = run()
        except KeyboardInterrupt:
            raise
        except BaseException as e:
            got = failed(e)
        ok = got == want
        print(f"PLAN {engine}: rows as the reference's and the model's: {ok}", flush=True)
        if not ok:
            print(f"PLAN {engine} rows:", got, flush=True)
    print("PLAN model rows:", want, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("what", choices=["duckdb", "polars", "spark", "plan"])
    parser.add_argument("engines", nargs="*", default=["duckdb", "polars", "spark"])
    parser.add_argument("--differing", action="store_true", help="print only rows that differ")
    parser.add_argument("--limit", type=int, default=None, help="spark: the first cases only")
    args = parser.parse_args()
    match args.what:
        case "duckdb":
            run_duckdb(args.differing)
        case "polars":
            run_polars(args.differing)
        case "spark":
            run_spark(args.differing, args.limit)
        case _:
            run_plan(args.engines)


if __name__ == "__main__":
    main()
