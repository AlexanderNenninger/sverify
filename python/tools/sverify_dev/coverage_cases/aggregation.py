"""Coverage cases: aggregation."""

from __future__ import annotations

from ibis import _

from sverify._engines import SUPPORTED
from sverify_dev.coverage_cases._common import (
    NO_LISTS_SNOWFLAKE,
    Case,
    R,
    V,
    case,
    t,
)

CASES: list[Case] = [
    case("aggregation", "count()", V, lambda: t.aggregate(n=t.count())),
    case("aggregation", "group_by sum", V, lambda: t.group_by("name").aggregate(s=t.qty.sum())),
    case(
        "aggregation",
        "count, max, mean",
        V,
        lambda: t.group_by("name").aggregate(n=t.count(), m=t.qty.max(), a=t.amount.mean()),
    ),
    case(
        "aggregation",
        "arithmetic over aggregates",
        V,
        lambda: t.group_by("name").aggregate(
            ratio=t.qty.sum() / t.id.sum(), spread=t.qty.max() - t.qty.min()
        ),
    ),
    case("aggregation", "nunique", V, lambda: t.group_by("name").aggregate(n=t.id.nunique())),
    case(
        "aggregation",
        "first, last ordered",
        V,
        lambda: t.group_by("name").aggregate(
            f=t.qty.first(order_by=t.id), l=t.qty.last(order_by=t.id)
        ),
    ),
    case(
        "aggregation",
        "group_concat ordered",
        V,
        lambda: t.group_by("qty").aggregate(s=t.name.group_concat(", ", order_by=t.id)),
    ),
    case(
        "aggregation",
        "group_concat",
        V,
        lambda: t.group_by("qty").aggregate(s=t.name.group_concat(", ")),
    ),
    case(
        "aggregation",
        "approx_nunique",
        R,
        lambda: t.group_by("name").aggregate(n=t.id.approx_nunique()),
    ),
    case(
        "aggregation",
        "any, all",
        V,
        lambda: t.group_by("name").aggregate(a=(t.qty > 0).any(), b=t.flag.all()),
    ),
    case(
        "aggregation",
        "bit_and, bit_or, bit_xor",
        V,
        lambda: t.group_by("name").aggregate(
            a=t.qty.bit_and(), o=t.qty.bit_or(), x=t.qty.bit_xor()
        ),
    ),
    case(
        "aggregation",
        "sum(where=)",
        V,
        lambda: t.group_by("name").aggregate(s=t.qty.sum(where=t.flag)),
    ),
    case(
        "aggregation",
        "having",
        V,
        # Ibis types `having` too narrowly; it accepts deferred conditions.
        lambda: t.group_by("name").having(_.count() > 1).aggregate(n=t.count()),  # pyrefly: ignore
    ),
    case("aggregation", "value_counts", V, lambda: t.name.value_counts()),
    # More values than there are: which of the tied ones a smaller `k` keeps is open.
    case("aggregation", "topk", V, lambda: t.name.topk(100)),
    case("aggregation", "distinct", V, lambda: t.select("name").distinct()),
    case("aggregation", "distinct(on=)", V, lambda: t.distinct(on="name", keep="first")),
    case("aggregation", "std", V, lambda: t.aggregate(s=t.amount.std())),
    case(
        "aggregation",
        "cov, corr",
        V,
        lambda: t.group_by("name").aggregate(
            c=t.amount.cov(t.qty), r=t.amount.corr(t.qty, how="pop")
        ),
    ),
    case(
        "aggregation",
        "first, last include_null",
        V,
        lambda: t.group_by("name").aggregate(
            f=t.qty.first(order_by=t.ts, include_null=True),
            l=t.qty.last(order_by=t.ts, include_null=True),
        ),
    ),
    case("aggregation", "collect", V, lambda: t.group_by("name").aggregate(xs=t.qty.collect())),
    case(
        "aggregation",
        "collect ordered",
        V,
        lambda: t.group_by("name").aggregate(xs=t.qty.collect(order_by="qty")),
    ),
    case(
        "aggregation",
        "collect include_null",
        V,
        lambda: t.group_by("name").aggregate(xs=t.qty.collect(include_null=True)),
    ),
    case("aggregation", "scalar subquery", V, lambda: t.filter(t.qty > t.qty.mean())),
    case(
        "aggregation",
        "unnest",
        V,
        lambda: t.group_by("name").aggregate(xs=t.qty.collect()).unnest("xs"),
    ),
    case(
        "aggregation",
        "median, quantile",
        V,
        lambda: t.group_by("flag").aggregate(
            m=t.qty.median(), q=t.amount.quantile(0.9), s=t.name.median()
        ),
    ),
    case("aggregation", "mode", V, lambda: t.group_by("name").aggregate(m=t.qty.mode())),
    case(
        "aggregation",
        "mode of an expression",
        V,
        lambda: t.group_by("name").aggregate(m=(t.qty + 1).mode()),
    ),
    case("aggregation", "arbitrary", V, lambda: t.group_by("name").aggregate(a=t.qty.arbitrary())),
    case("aggregation", "nunique of rows", V, lambda: t.aggregate(n=t.nunique(where=t.qty > 1))),
    case(
        "aggregation",
        "argmin, argmax",
        V,
        lambda: t.group_by("name").aggregate(a=t.qty.argmin(t.amount), b=t.id.argmax(t.qty)),
    ),
    case("aggregation", "approx_median", R, lambda: t.aggregate(m=t.amount.approx_median())),
    case(
        "aggregation",
        "quantile of several",
        V,
        lambda: t.aggregate(q=t.amount.quantile([0.25, 0.75])),
    ),
]

REFUSED: dict[str, dict[str, str]] = {
    "cov, corr": {"snowflake": "see the open coverage issues"},
    "first, last ordered": {"snowflake": "see the open coverage issues"},
    "distinct(on=)": {"snowflake": "see the open coverage issues"},
    "arbitrary": {"snowflake": "see the open coverage issues"},
    "group_concat ordered": {"snowflake": "see the open coverage issues"},
    "group_concat": {"snowflake": "see the open coverage issues"},
    "median, quantile": {"snowflake": "see the open coverage issues"},
    "mode": {"snowflake": "see the open coverage issues"},
    "mode of an expression": {"snowflake": "see the open coverage issues"},
    "quantile of several": {"snowflake": "see the open coverage issues"},
    "argmin, argmax": {"snowflake": "see the open coverage issues"},
    "collect": NO_LISTS_SNOWFLAKE,
    "collect ordered": NO_LISTS_SNOWFLAKE,
    # It is a `flatten`, which only the DuckDB writer has.
    "collect include_null": {
        **{e: r"flatten\(\) .* runs on duckdb only" for e in SUPPORTED if e != "duckdb"},
        **NO_LISTS_SNOWFLAKE,
    },
    "first, last include_null": NO_LISTS_SNOWFLAKE,
    "unnest": NO_LISTS_SNOWFLAKE,
    # Snowflake's VAR_SAMP and STDDEV of doubles cancel catastrophically
    # (Snowflake behaviour recorded privately).
}

UNORDERED_LISTS = {"collect", "collect include_null"}

# DuckDB's own QUANTILE_CONT may round its interpolation past the values,
# which the written plan keeps between them (#53).
APPROXIMATE = {"std", "cov, corr", "median, quantile", "quantile of several"}

# Each reason names what allows the difference (D74, ruling 425): its row of
# D74, its class under D47, the decision under which the reference raises, or
# the test that shows agreement (`tests/test_coverage_skips.py` checks it).
NO_DUCKDB_SQL = {
    # CORR is NULL for fewer than two pairs or a flat side (the SQL standard);
    # DuckDB's own CORR gives NaN there (#54).
    "cov, corr": "D74 row 8: DuckDB's CORR gives NaN where the reference gives NULL",
    # Rows tied in the order go in Lean's list order in the written plan; in
    # Ibis's own SQL, in DuckDB's (`Rel.windowsTotal` reports it, #55).
    "first, last ordered": "D47 tie_order: ties in ORDER BY are the engine's",
    # Without an order, Ibis's own FIRST takes any row's value.
    "distinct(on=)": "D47 tie_pick: FIRST without ORDER BY is any row's value",
    "arbitrary": "D47 tie_pick: FIRST without ORDER BY is any row's value",
    "group_concat ordered": "D47 tie_order: ties in ORDER BY are the engine's",
    "group_concat": "D47 tie_order: without ORDER BY the order is the engine's",
    # Ibis writes MODE(x), whose ties DuckDB breaks in its own order; the
    # plan takes the smallest of them (#53).
    "mode": "D47 tie_pick: DuckDB's MODE breaks ties in its own order",
    "mode of an expression": "D47 tie_pick: DuckDB's MODE breaks ties in its own order",
    # Ibis writes FIRST(x ORDER BY y), which keeps a NULL x; ARG_MIN skips it.
    "argmin, argmax": "D74 row 10: Ibis's FIRST keeps a NULL x; D47 tie_pick: ties",
}
