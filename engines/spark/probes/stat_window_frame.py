"""Can the Spark writer emit a statistic over a window frame, and what does Spark run (#5240)?

For `VAR`, `COVAR` and `CORR` over a rows frame (`sverify.engines.plan.to_sql` in the Spark
dialect, then Spark's physical plan of the statement): the SQL, or the refusal, and the plan's
window and aggregate operators. Run: `python stat_window_frame.py`.
"""

import ibis
import pyarrow as pa

from sverify.engines.plan import to_sql
from sverify.ibis_substrait import to_substrait_json
from sverify_spark import engine as E
from sverify_spark.dialect import SPARK

T = ibis.table({"g": "!int64", "x": "!float64", "y": "!float64", "k": "!int64"}, name="t")
FRAMES = {
    "rows 3 preceding": ibis.window(group_by="g", order_by="k", preceding=3, following=0),
    "unbounded preceding": ibis.window(group_by="g", order_by="k", preceding=None, following=0),
    "whole partition": ibis.window(group_by="g"),
}
STATS = {"var": lambda: T.x.var(), "covar": lambda: T.x.cov(T.y), "corr": lambda: T.x.corr(T.y)}


def main() -> None:
    tbl = pa.table(
        {
            "g": [1] * 6,
            "x": [0.1 * i for i in range(6)],
            "y": [i * i * 0.1 for i in range(6)],
            "k": list(range(6)),
        },
        schema=pa.schema(
            [pa.field(c, pa.int64() if c in "gk" else pa.float64(), False) for c in "gxyk"]
        ),
    )
    spark = E.session()
    print("spark", spark.version)
    for fname, f in STATS.items():
        for wname, w in FRAMES.items():
            plan = to_substrait_json(T.select(v=f().over(w)))
            try:
                sql = to_sql(plan, dialect=SPARK)
            except Exception as e:
                print(f"{fname} over {wname}: refused: {type(e).__name__}: {str(e)[:120]}")
                continue
            print(f"{fname} over {wname}: written, {len(sql)} characters of SQL")
            tbl_df = spark.createDataFrame(tbl.to_pandas())
            tbl_df.createOrReplaceTempView("t")
            physical = spark.sql(sql)._jdf.queryExecution().executedPlan().toString()
            lines = [
                ln.strip() for ln in physical.splitlines() if "Window" in ln or "Aggregate" in ln
            ]
            print("   ", *lines[:6], sep="\n    ")


if __name__ == "__main__":
    main()
