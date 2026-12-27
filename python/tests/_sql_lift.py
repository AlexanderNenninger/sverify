"""What the tests of sverify's own lift (`sverify.sql_lift`, #239) share:
the orders and customers tables, their rows, and their schemas. The tests
are split by area, in `test_sql_lift_<area>.py`."""

import datetime as dt
import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import ibis
import pyarrow as pa
import sqlglot.expressions as sge

from _pipelines import arrow_table as table

ORDERS = pa.schema(
    [
        pa.field("id", pa.int64(), nullable=False),
        pa.field("customer", pa.string()),
        pa.field("amount", pa.int64(), nullable=False),
        pa.field("qty", pa.int32()),
        pa.field("price", pa.float64()),
        pa.field("cost", pa.decimal128(15, 2)),
        pa.field("day", pa.date32()),
        pa.field("placed", pa.timestamp("us")),
    ]
)
CUSTOMERS = pa.schema([pa.field("name", pa.string()), pa.field("region", pa.string())])

ORDER_ROWS = [
    (1, "ada", 5, 3, 2.5, Decimal("10.50"), dt.date(2024, 1, 1), dt.datetime(2024, 1, 1, 9, 30)),
    (2, "bob", 7, None, 0.0, Decimal("3.25"), dt.date(2024, 1, 2), dt.datetime(2024, 1, 7, 23, 59)),
    (3, "ada", 0, 4, -1.5, None, dt.date(2024, 2, 1), None),
    (4, "cy", 9, 2, None, Decimal("0.01"), None, dt.datetime(2023, 12, 31, 0, 0, 1)),
    (5, None, 2, 7, 10.0, Decimal("99.99"), dt.date(2023, 12, 31), dt.datetime(2024, 3, 31, 12)),
]
CUSTOMER_ROWS = [("ada", "eu"), ("bob", "us"), ("dan", "eu")]
TABLES = {"orders": table(ORDERS, ORDER_ROWS), "customers": table(CUSTOMERS, CUSTOMER_ROWS)}
SCHEMAS = {n: ibis.Schema.from_pyarrow(t.schema) for n, t in TABLES.items()}

#: Names SQLGlot would parse as something else than the name (#6359): a parameter, a
#: placeholder, a quoted name or a string, and a name with a comment or a `;`.
ODD_NAMES = ("$id", "@id", ":id", '"id"', "'id'", "id;", "id--", "$1", "we ird", "a.b")

#: A query for each place a name goes through SQLGlot. `{n}` is the odd name; the tables
#: are z(id, n) and w(n, k), and the table n(id, v) for the last ones.
NAME_QUERIES = {
    "star": "SELECT * FROM z",
    "column": "SELECT {n}, z.{n} AS q FROM z",
    "derived star": "SELECT s.* FROM (SELECT * FROM z) s",
    "where": "SELECT id FROM z WHERE {n} > 1",
    "group": "SELECT {n}, COUNT(*) AS c FROM z GROUP BY {n} ORDER BY {n}",
    "window": "SELECT ROW_NUMBER() OVER (PARTITION BY {n} ORDER BY id, {n}) AS w FROM z",
    "using": "SELECT * FROM z JOIN w USING ({n})",
    "natural": "SELECT * FROM z NATURAL JOIN w",
    "on": "SELECT z.id, w.k FROM z JOIN w ON z.{n} = w.{n}",
    "cte columns": "WITH c(id, {n}) AS (SELECT id, {n} FROM z) SELECT * FROM c",
    "swapped": "SELECT id AS {n}, {n} AS id FROM z",
    "exclude": "SELECT * EXCLUDE ({n}) FROM z",
    "correlated": "SELECT id FROM z WHERE id > (SELECT MIN(w.k) FROM w WHERE w.{n} = z.{n})",
    "table": "SELECT {n}.id FROM {n}",
    "table star": "SELECT * FROM {n}",
}


def _put(value: Any, old: str, new: str) -> Any:
    """`value`, a plan's JSON, with each string `old` as `new`."""
    if isinstance(value, dict):
        return {k: _put(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        return [_put(v, old, new) for v in value]
    return new if value == old else value


def assert_names_are_only_names(
    lift: Callable[[str, dict[str, ibis.Schema]], Any],
    dialect: str,
    name: str,
    shape: str,
    dtype: str = "int64",
) -> None:
    """`shape` of `NAME_QUERIES` gives the same plan for the column or table `name`
    as for a plain name, apart from the name."""

    def lifted(n: str) -> tuple[Any, list[str]]:
        quoted = sge.to_identifier(n, quoted=True).sql(dialect)
        upper = dialect == "snowflake"
        tables = {
            t.upper() if upper else t: ibis.schema({c.upper() if upper else c: dtype for c in cs})
            for t, cs in {"z": ("id", n), "w": (n, "k")}.items()
        }
        if shape.startswith("table"):
            # A key is a path of names as SQL writes it, so a dot or a quote in one is quoted.
            key = quoted if "." in n or '"' in n else n
            tables[key] = ibis.schema({c.upper() if upper else c: dtype for c in ("id", "v")})
            n = key
        out = lift(NAME_QUERIES[shape].format(n=quoted), tables)
        return _put(json.loads(json.dumps(out.plan)), n, "?"), [
            "?" if c == n else c for c in out.schema
        ]

    if dialect == "snowflake":
        name = name.upper()
    assert lifted(name) == lifted("ZQ" if dialect == "snowflake" else "zq")
