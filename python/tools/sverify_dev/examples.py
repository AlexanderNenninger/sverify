"""Example pipelines over a small orders/customers schema, as Ibis expressions.

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

Used by the tests and in the docs (the `df_*.json` golden fixtures were
captured from them, see `tests/fixtures/README.md`). The
tables are unbound: `ibis.to_sql` (and so incremental maintenance)
compiles them without a backend, and any connection with tables of the same
names and columns can run them.
"""

import ibis

from sverify import _refresh_checks as checks

ORDERS_SCHEMA = {"id": "int64", "customer": "string", "amount": "int64"}
CUSTOMERS_SCHEMA = {"name": "string", "city": "string"}

orders = ibis.table(ORDERS_SCHEMA, name="orders")
customers = ibis.table(CUSTOMERS_SCHEMA, name="customers")

#: Pipelines in the incremental fragment, of those that `sverify.testing.assert_refresh`
#: refreshes.
PIPELINES: dict[str, ibis.Table] = {
    "filter_project": checks.filter_project(orders),
    "inner_join": checks.inner_join(orders, customers),
    "union_all": checks.union_all(orders),
    "cross_filter": checks.cross_filter(orders, customers),
    "self_join": checks.self_join(orders),
    "filter_join_compute": checks.filter_join_compute(orders, customers),
}

#: Pipelines outside the fragment, which a standalone `IncrementalView` must refuse.
UNSUPPORTED: dict[str, ibis.Table] = {
    "left_join": checks.left_join(orders, customers),
    "aggregate": orders.group_by("customer").aggregate(mean=orders.amount.mean()),
}


def create_tables(con, orders_rows=(), customers_rows=()) -> None:
    """Create `orders` and `customers` on a connection (`sverify.connect()`)."""

    con.create("orders", ibis.schema(ORDERS_SCHEMA), orders_rows)
    con.create("customers", ibis.schema(CUSTOMERS_SCHEMA), customers_rows)
