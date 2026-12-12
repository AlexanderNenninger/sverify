"""Spark's cast of a double to a decimal at a precision's edge (#3743, ruling 414).

Run: python double_to_decimal_precision_edge.py

The double product `x * 10^s` the reference rounds fits the precision, while the
double's shortest text, rounded half up, does not: `9.995` is 9.99499999...
in binary, its product 999.4999999999999 rounds to 999 (9.99 at DECIMAL(3,2)),
its text "9.995" to 10.00. A last case, `9.985`, fits both ways.
"""

from decimal import Decimal

from pyspark.sql import SparkSession

#: (double literal, target precision, target scale)
CASES = [("9.995D", 3, 2), ("0.995D", 2, 2), ("99.995D", 4, 2), ("9.985D", 3, 2)]


def main() -> None:
    for lit, _, s in CASES:
        x = float(lit[:-1])
        print(lit, "exact", Decimal(x), "product", x * 10**s)
    spark = (
        SparkSession.builder.master("local[1]")
        .config("spark.ui.enabled", "false")
        .config("spark.driver.memory", "1g")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("ERROR")
    for ansi in ("true", "false"):
        spark.conf.set("spark.sql.ansi.enabled", ansi)
        for lit, p, s in CASES:
            q = f"SELECT CAST({lit} AS DECIMAL({p},{s})) AS v"
            try:
                print("ansi", ansi, q, "->", spark.sql(q).collect()[0][0])
            except Exception as e:  # noqa: BLE001 - the error class is the observation
                print("ansi", ansi, q, "-> ERROR", str(e).splitlines()[0][:80])
    print("spark", spark.version)
    spark.stop()


if __name__ == "__main__":
    main()
