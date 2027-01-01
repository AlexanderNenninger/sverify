"""Which operators skip an operand that raises, on a row where the other operand decides (#6944)?

`g` is `CAST(x AS BIGINT)` on a row where `x` is 1e300, so it raises wherever the engine computes
it. Each query runs as sverify writes it, beside an operand that is NULL in the row (or FALSE,
TRUE, or the first argument of a `COALESCE`), or beside a constant. The reference evaluates both
sides, except in the operand of an `AND` or `OR` that stands after the one that decides, and in
the arm of a `CASE` no row takes.

`python skipped_operands.py duckdb`, or `polars` or `spark`, prints what each query gives: a raise,
or rows where the engine skipped `g`. Each query also runs on a row where `g` is 3, as a control."""

import sys

import ibis

import sverify as sv
from sverify.engine import run_plan, written_plan
from sverify.ibis_substrait import to_substrait_json

T = ibis.table(
    {"id": "int64", "k": "int64", "b": "boolean", "s": "string", "x": "float64"}, name="t"
)
G = T.x.cast("int64")
NULL = ibis.null("int64")
COLUMNS = {  # by name: the expression, then `k` and `b` on the row
    "k + g": (T.k + G, None, None),
    "g + k": (G + T.k, None, None),
    "g * k": (G * T.k, None, None),
    "g < k": (G < T.k, None, None),  # noqa: SIM300
    "k - g": (T.k - G, None, None),
    "k * g": (T.k * G, None, None),
    "k // g": (T.k // G, None, None),
    "k % g": (T.k % G, None, None),
    "k & g": (T.k & G, None, None),
    "abs(k + g)": ((T.k + G).abs(), None, None),
    "(k + g) IS NULL": ((T.k + G).isnull(), None, None),
    "k = g": (T.k == G, None, None),
    "k <> g": (T.k != G, None, None),
    "k < g": (T.k < G, None, None),
    "k IS NOT DISTINCT FROM g": (T.k.identical_to(G), None, None),
    "k BETWEEN g AND g + 1": (T.k.between(G, G + 1), None, None),
    "k IN (g, 1)": (T.k.isin([G, 1]), None, None),
    "nullif(k, g)": (T.k.nullif(G), None, None),
    "greatest(k, g)": (ibis.greatest(T.k, G), None, None),
    "coalesce(k, g)": (ibis.coalesce(T.k, G), 1, None),
    "s || g": (T.s + G.cast("string"), None, None),
    "substr(s, g)": (T.s.substr(G, 2), None, None),
    "b AND g > 0": (T.b & (G > 0), None, False),
    "g > 0 AND b": ((G > 0) & T.b, None, False),
    "b OR g > 0": (T.b | (G > 0), None, True),
    "g > 0 OR b": ((G > 0) | T.b, None, True),
    "b XOR g > 0": (T.b ^ (G > 0), None, None),
    "CASE WHEN b THEN g ELSE 0 END": (ibis.ifelse(T.b, G, 0), None, False),
    "g": (G, None, None),
    "NULL + g": (NULL + G, 1, None),
    "g * NULL": (G * NULL, 1, None),
    "NULL < g": (NULL < G, 1, None),
    "nullif(NULL, g)": (NULL.nullif(G), 1, None),
    "NULL IN (g, 1)": (NULL.isin([G, 1]), 1, None),
    "greatest(NULL, g)": (ibis.greatest(NULL, G), 1, None),
    "g > 0 AND FALSE": ((G > 0) & ibis.literal(False), 1, None),
    "g > 0 OR TRUE": ((G > 0) | ibis.literal(True), 1, None),
}
QUERIES = {name: (T.select(q=e), k, b) for name, (e, k, b) in COLUMNS.items()} | {
    "g, not read": (T.select("id", q=G).select("id"), None, None),
    "g below a filter on k": (T.select("k", q=G).filter(ibis._.k > 0), -1, None),
    "WHERE k + g > 0": (T.filter(T.k + G > 0).select("id"), None, None),
    "WHERE k < g": (T.filter(T.k < G).select("id"), None, None),
    "WHERE k IN (g, 2)": (T.filter(T.k.isin([G, 2])).select("id"), None, None),
    "sum(k + g)": (T.aggregate(q=(T.k + G).sum()), None, None),
    "sum(k * g)": (T.aggregate(q=(T.k * G).sum()), None, None),
    "sum(nullif(k, g))": (T.aggregate(q=T.k.nullif(G).sum()), None, None),
}


def answer(engine: str, query: ibis.Table, row: tuple[object, ...]) -> str:
    con = sv.connect(engine="duckdb" if engine == "spark" else engine)
    con.create("t", T.schema(), [row])
    try:
        out = run_plan(con, written_plan(to_substrait_json(query)), engine)
    except Exception as e:
        text = " ".join(str(e).split())
        fired = any(w in text for w in ("out of range", "CAST_OVERFLOW"))
        return "raises" if fired else f"OTHER {type(e).__name__} {text[:200]}"
    return f"skipped: {[tuple(r.values()) for r in out.to_pylist()]}"


def main() -> None:
    engine = sys.argv[1]
    for name, (query, k, b) in QUERIES.items():
        control = answer(engine, query, (1, 2, True, "a", 3.0))
        assert control.startswith("skipped"), (name, control)  # it gives rows
        print(f"{name}: {answer(engine, query, (1, k, b, None, 1e300))}", flush=True)


if __name__ == "__main__":
    main()
