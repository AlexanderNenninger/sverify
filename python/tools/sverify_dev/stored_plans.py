"""The stored form of a set of plans, per release: what a sink's record holds
as `plan` (`plan_digest`). A node resumes on a sink only where its plan still
has the form the sink recorded, so a changed form computes it again after an
upgrade, and refuses it where only the sink holds its final time buckets
(ruling 518). `tests/test_stored_plans.py` compares today's forms with a
release's.

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of
sverify's API. It runs on a release installed from PyPI as well as on this
checkout, and writes the digests of the plans below under that release:

    <venv with sverify==X>/bin/python tools/sverify_dev/stored_plans.py tests/formats/X/plans.json

The SQL is kept in `tests/formats/plans.json`: shapes of dates and times, and
a part of the catalogue.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import ibis
from ibis import _

from sverify.engine import written_plan
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import plan_digest

QUERIES = Path(__file__).parents[2] / "tests" / "formats" / "plans.json"


def ibis_plans() -> dict[str, ibis.Table]:
    """One expression per construct a stored node commonly has."""
    s = ibis.table({"host": "string", "ts": "timestamp(6)", "cpu": "int64"}, name="samples")
    o = ibis.table(
        {
            "id": "int64",
            "amount": "int64",
            "x": "float64",
            "name": "string",
            "d": "date",
            "cid": "int64",
        },
        name="orders",
    )
    c = ibis.table(
        {"id": "int64", "region": "string", "rate": "decimal(12,2)", "z": "timestamp('UTC',6)"},
        name="customers",
    )
    n = ibis.table({"id": "!int64", "amount": "!int64"}, name="strict")
    a = ibis.table({"id": "int64", "xs": "array<int64>"}, name="lists")
    w = ibis.window(group_by=o.name, order_by=o.id)
    running = ibis.cumulative_window(group_by=o.name, order_by=o.id)
    on = o.cid == c.id
    hour = s.ts.truncate("h").name("bucket")
    return {
        "hourly": s.group_by(["host", hour]).aggregate(n=s.count(), cpu=s.cpu.sum(), p=s.cpu.max()),
        "daily": s.group_by(s.ts.truncate("D").name("b")).aggregate(n=s.count()),
        "filter_int": o.filter(o.amount > 10).select("id", "amount"),
        "filter_text": o.filter(o.name == "n1"),
        "like": o.filter(o.name.like("a%")),
        "contains": o.filter(o.name.contains("x")),
        "in": o.filter(o.name.isin(["a", "b"])),
        "not_null": o.filter(o.name.notnull()),
        "join": o.join(c, on).select(o.id, "region", v=o.amount * c.rate),
        "left_join": o.left_join(c, on).select(o.id, "region"),
        "outer_join": o.outer_join(c, on).select(a=o.id, b=c.id),
        "semi_join": o.semi_join(c, on),
        "anti_join": o.anti_join(c, on),
        "row_number": o.mutate(r=ibis.row_number().over(w)),
        "rank": o.mutate(r=ibis.rank().over(w)),
        "lag": o.mutate(r=o.amount.lag().over(w)),
        "running_sum": o.mutate(r=o.amount.sum().over(running)),
        "timestamp_parts": s.select("host", d=s.ts.date(), h=s.ts.hour(), y=s.ts.year()),
        "timestamp_add": s.select(t=s.ts + ibis.interval(days=1)),
        "timestamp_filter": s.filter(s.ts >= ibis.timestamp("2026-01-01")),
        "date_filter": o.filter(o.d >= ibis.date("2026-01-01")),
        "zoned_filter": c.filter(c.z >= ibis.timestamp("2026-01-01", timezone="UTC")).select("id"),
        "decimal_sum": c.group_by("region").aggregate(r=c.rate.sum(), a=c.rate.mean()),
        "decimal_arithmetic": c.select("id", a=c.rate * 2, b=c.rate + c.rate),
        "decimal_cast": c.select("id", k=c.rate.cast("decimal(14,3)")),
        "decimal_filter": c.filter(c.rate > 1),
        "double_aggregates": o.group_by("name").aggregate(a=o.x.mean(), v=o.x.var(), m=o.x.sum()),
        "double_arithmetic": o.select(a=o.x / 2, b=o.x * o.amount, r=o.x.round(2)),
        "totals": o.group_by(par=o.id % 2).aggregate(s=o.amount.sum(), n=o.count()),
        "nunique": o.group_by("name").aggregate(u=o.id.nunique()),
        "distinct": o.select("name").distinct(),
        "case": o.select("id", b=ibis.cases((o.amount > 5, "hi"), else_="lo")),
        "coalesce": o.select(a=o.name.fill_null("?")),
        "upper_length": o.select(u=o.name.upper(), l=o.name.length(), c=o.name + "x"),
        "substr": o.select(s=o.name.substr(0, 2)),
        "casts": o.select(t=o.amount.cast("string"), f=o.x.cast("int64")),
        "union": o.select("id").union(c.select("id")),
        "difference": o.select("id").difference(c.select("id")),
        "limit": o.order_by("id").limit(3),
        "not_null_columns": n.filter(n.amount > 1).select("id", "amount"),
        "having": o.group_by("name").aggregate(n=o.count()).filter(_.n > 1),
        "abs": o.select(f=o.x.abs()),
        "regex_search": o.filter(o.name.re_search("1$")),
        "regex_class_edge_dash": o.filter(o.name.re_search("^[a-z0-9-]+$")),
        "integer_division": o.select(q=o.amount // 3, r=o.amount % 3),
        "list_cast_to_double": a.select("id", y=a.xs.cast("array<float64>")),
        "list_cast_to_narrower": a.select("id", y=a.xs.cast("array<int32>")),
    }


def digests() -> dict[str, str]:
    """Each plan's digest without `MEANING_CHANGES`: its form alone. A plan
    this release refuses is left out."""
    from sverify_duckdb.sql import lift_duckdb

    out: dict[str, str] = {}

    def add(name: str, plan: Any) -> None:
        out[name] = plan_digest(written_plan(plan), ())

    for name, expr in ibis_plans().items():
        add(f"ibis:{name}", to_substrait_json(expr))
    kept = json.loads(QUERIES.read_text(encoding="utf-8"))
    for name, (query, tables) in kept["queries"].items():
        schemas = {t: ibis.schema(kept["tables"][t]) for t in tables}
        add(f"sql:{name}", json.dumps(lift_duckdb(query, schemas, "portable").plan))
    return out


def write(out: Path) -> None:
    """Write the digests under this release to `out`, which must not exist:
    a release's are written once, since a checkout's would hide every change."""
    if out.exists():
        raise SystemExit(f"{out} exists: a release's digests are written once")
    out.write_text(json.dumps(digests(), indent=1, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python tools/sverify_dev/stored_plans.py <plans.json>")
    write(Path(sys.argv[1]))
