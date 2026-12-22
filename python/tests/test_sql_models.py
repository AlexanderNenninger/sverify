"""SQL models: a transform's body in SQL (`sv.sql`), as a node like any other."""

import pyarrow as pa
import pytest
from deltalake import DeltaTable
from ibis import _

import sverify as sv
from _pipelines import arrow_table as table
from _pipelines import paid_nonzero as paid
from _pipelines import rows
from sverify.engines import ENGINES, UnsupportedError, run
from sverify.errors import PreconditionError, VerificationError
from sverify.io import Changes, DeltaSink, StaticSource

ORDERS = pa.schema(
    [
        pa.field("id", pa.int64(), nullable=False),
        pa.field("customer", pa.string()),
        pa.field("amount", pa.int64(), nullable=False),
    ]
)
CUSTOMERS = pa.schema([pa.field("name", pa.string()), pa.field("region", pa.string())])


def sources():
    orders = StaticSource(
        table(ORDERS, [(1, "ada", 5), (2, "bob", 7), (3, "ada", 0)]), version=1, name="orders"
    )
    customers = StaticSource(
        table(CUSTOMERS, [("ada", "eu"), ("bob", "us")]), version=1, name="customers"
    )
    return orders, customers


@sv.transform(
    requires={"orders": ["amount > 0"]},
    ensures=["total >= 0", "total IS NOT NULL", sv.unique("customer")],
)
def per_customer(orders):
    return sv.sql(
        "SELECT customer, coalesce(sum(amount), 1) AS total FROM orders GROUP BY customer",
        tables={"orders": orders},
    )


@sv.transform(requires={"t": [_.total >= 0, _.total.notnull()]}, ensures=[_.total > 6])
def large(t):
    return t.filter(t.total > 6)


def test_a_sql_node_between_ibis_nodes_fuses():
    orders, _customers = sources()
    node = large(per_customer(paid(orders)))
    report = node.refresh()
    assert [s.node for s in report.nodes] == ["large"]
    assert node.versions == {"orders": 1}
    assert rows(node) == [("bob", 7)]
    # Composed: `large` builds on what the SQL model proved.
    assert large.report is not None and large.report.verdict == sv.Verdict.PROVED
    orders.apply(Changes(inserts=[(4, "ada", 3)]))
    node.refresh()
    assert rows(node) == [("ada", 8), ("bob", 7)]


def test_a_stored_sql_node_is_read_downstream(tmp_path):
    orders, _customers = sources()
    stored = per_customer(paid(orders)).write(DeltaSink(str(tmp_path / "per_customer")))
    node = large(stored)
    report = node.refresh()
    assert [s.node for s in report.nodes] == ["per_customer", "large"]
    assert node.versions == {"per_customer": DeltaTable(tmp_path / "per_customer").version()}
    assert rows(node) == [("bob", 7)]


def test_a_sql_node_reads_several_inputs():
    orders, customers = sources()

    @sv.transform(
        requires={"orders": [sv.unique("id")], "customers": [sv.unique("name")]},
        ensures=[sv.unique("id")],
    )
    def regions(orders, customers):
        return sv.sql(
            "SELECT o.id, c.region FROM orders o JOIN customers c ON o.customer = c.name",
            tables={"orders": orders, "customers": customers},
        )

    node = regions(orders, customers)
    node.refresh()
    assert rows(node) == [(1, "eu"), (2, "us"), (3, "eu")]
    customers.apply(Changes(deletes=[("bob", "us")], inserts=[("bob", "eu")]))
    node.refresh()
    assert rows(node) == [(1, "eu"), (2, "eu"), (3, "eu")]


def test_an_unproved_ensures_raises_when_the_node_is_built():
    orders, _customers = sources()

    @sv.transform(ensures=["total > 0"])
    def totals(orders):
        return sv.sql("SELECT sum(amount) AS total FROM orders", tables={"orders": orders})

    with pytest.raises(VerificationError, match="total > 0"):
        totals(orders)


@pytest.mark.parametrize("engine", ENGINES)
def test_engines_give_the_rows_of_run(engine):
    orders, _customers = sources()
    node = per_customer(paid(orders))
    node.refresh(engine=engine)
    con = sv.connect()
    con.put("orders", orders.table)
    want = sorted(tuple(r.values()) for r in run(con, node.internal_plan, engine).to_pylist())
    assert rows(node) == want == [("ada", 5), ("bob", 7)]


def test_a_fused_sql_node_checks_its_fused_report():
    """Ruling 483, F (G2, G4): `per_customer` assumes its SUM fits 64 bits and
    reads `paid`'s result, computed in the same view, which no refresh holds.
    The view checks the report of its fused query over the stored `orders`
    instead: it builds, takes that check, and refreshes. (`paid`'s bound
    `amount < 10**9` keeps a sum past 64 bits out of reach here; the hold is
    `test_refresh_overflow`'s.)"""
    orders, _customers = sources()
    node = per_customer(paid(orders))
    assert node.refresh().outcome != "held"
    view = node._stage.view
    assert [a.report for a in view.assumed]
    orders.apply(Changes(inserts=table(ORDERS, [(4, "bob", 1)])))
    assert node.refresh().outcome != "held"
    assert rows(node) == [("ada", 5), ("bob", 8)]


def test_refused_sql_says_what_is_refused():
    orders, _customers = sources()

    @sv.transform()
    def money(orders):
        return sv.sql(
            "SELECT corr(CAST(amount AS DOUBLE), 1.0) OVER (ORDER BY amount) AS m FROM orders",
            tables={"orders": orders},
        )

    with pytest.raises(UnsupportedError, match="over a window is not supported"):
        money(orders)

    @sv.transform()
    def missing(orders):
        return sv.sql("SELECT * FROM nope", tables={"orders": orders})

    with pytest.raises(UnsupportedError, match="nope"):
        missing(orders)


def test_sql_takes_tables_not_nodes():
    orders, _customers = sources()
    with pytest.raises(TypeError, match="inside a transform"):
        sv.sql("SELECT * FROM orders", tables={"orders": orders})


def test_sv_sql_stays_the_function():
    pytest.importorskip("sverify_snowflake.dialect")

    assert callable(sv.sql)


def test_sql_preconditions_are_checked_on_the_data():
    orders, _customers = sources()
    node = per_customer(orders)  # "amount > 0" on the source itself
    with pytest.raises(PreconditionError, match="amount > 0"):
        node.refresh()


@pytest.mark.parametrize("semantics", ["duckdb", "portable"])
def test_a_transform_takes_the_semantics_its_sql_names(semantics):
    """Ruling 405 Q2: `transform`'s default semantics is `verify`'s, inferred
    from the body's `sv.sql` steps, so a body whose SQL is all DuckDB's is
    verified under DuckDB's semantics, as `sv.verify` of the same expression."""
    query = "SELECT id, amount / 2.0 AS half FROM orders"

    @sv.transform(ensures=["half IS NOT NULL"])
    def halves(orders):
        return sv.sql(query, tables={"orders": orders}, semantics=semantics)

    report = halves.verify(tables={"orders": _ibis_table(ORDERS).schema()})
    expr = sv.sql(query, tables={"orders": _ibis_table(ORDERS)}, semantics=semantics)
    assert report.semantics == sv.verify(expr).semantics == semantics


def test_steps_that_name_different_semantics_are_portable():
    """Where the steps disagree, the default stays `"portable"` (#1288)."""
    t = _ibis_table(ORDERS)
    a = sv.sql("SELECT id, amount FROM t", tables={"t": t}, semantics="duckdb")
    b = sv.sql("SELECT id, amount FROM t", tables={"t": t})
    assert sv.verify(a.union(b)).semantics == "portable"


def _ibis_table(schema: pa.Schema):
    import ibis

    return ibis.table(ibis.Schema.from_pyarrow(schema), name="orders")


def test_a_refusal_keeps_the_lifts_fields() -> None:
    """#3682: `sv.sql` raises the lift's refusal again as `sverify.sql`'s,
    with its `construct`, `sql`, `hint` and `issue`."""
    with pytest.raises(UnsupportedError) as e:
        sv.sql("SELECT random() AS r FROM orders", tables={"orders": _ibis_table(ORDERS)})
    assert e.value.construct == "function rand"  # SQLGlot reads random() as Rand
    assert "random()" in (e.value.sql or "").lower()
    assert e.value.hint == "pass the value in as a column or a constant"
    assert isinstance(e.value.__cause__, UnsupportedError)
    assert (e.value.construct, e.value.sql) == (e.value.__cause__.construct, e.value.__cause__.sql)
