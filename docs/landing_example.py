"""The docs site's landing page shows this transform and the verdict it gets.

`docs_pages.py` reads both from this file without importing it, and
`tests/test_docs_pages.py` applies the transform and checks that the report
reads `VERDICT`, so the page can't drift from the checker.
"""

import pyarrow as pa
from ibis import _

import sverify as sv
from sverify.io import StaticSource

orders = StaticSource(
    pa.table({"id": [1, 2], "customer": ["ada", "bob"], "amount": [30, 5]}), name="orders"
)


# The page shows this in a narrow panel, so its lines stay short.
@sv.transform(
    requires={
        "orders": [
            _.amount >= 0,
            _.amount < 1_000_000_000,
            sv.unique("id"),
        ]
    },
    ensures=[
        _.doubled >= 22,
        _.doubled > 25,
        sv.unique("id"),
    ],
)
def big_orders(orders):
    big = orders.filter(
        orders.amount > 10
    )
    doubled = big.amount * 2
    return big.select(
        big.id, doubled=doubled
    )


#: `big_orders.report.details()` after `orders.pipe(big_orders)` raised.
VERDICT = """\
NOT proved: 1 of 3 postconditions not proved
requires orders: (_.amount >= 0)
requires orders: (_.amount < 1000000000)
requires orders: unique(id)
ensures (_.doubled >= 22): proved
ensures (_.doubled > 25): NOT proved: it may be FALSE on some rows
  counterexample: orders(id, customer, amount) = [(0, '', 11)] gives (id, doubled) = [(0, 22)]
  would hold with `_.amount.isnull() | (_.amount >= 13)` in the requires of 'orders'
ensures unique(id): proved
semantics: portable
known about the output:
  id: any integer or NULL
  doubled: an integer in [22, 1999999998]"""
