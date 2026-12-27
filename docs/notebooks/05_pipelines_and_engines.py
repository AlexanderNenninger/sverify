# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "ibis-framework==12.0.0",
#     "marimo",
#     "sverify[duckdb,delta,polars,spark]",
# ]
#
# [tool.uv.sources]
# sverify = { path = "../../python", editable = true }
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(width="compact", app_title="5. Pipelines and engines")


@app.cell(hide_code=True)
def _():
    import datetime as dt
    import json
    import math
    import os

    import ibis
    import marimo as mo
    import pyarrow as pa
    import sverify as sv
    from sverify import display

    # DuckDB and Polars are both installed here: DuckDB runs what names no
    # engine, unless SVERIFY_ENGINE in the environment says otherwise.
    os.environ.setdefault("SVERIFY_ENGINE", "duckdb")

    return dt, display, ibis, json, math, mo, pa, sv


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ← 4. [Contracts](?file=04_contracts.py)
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    # 5. Pipelines and engines

    Say the sales team presents a Monday report of orders by city. The
    report reads the cleaned orders, which read the raw `orders` feed. A
    few hundred orders change every hour, and a bad row anywhere below ends
    up on their slides. Recomputing every layer each time is slow.
    Hand-written incremental logic ("process the rows where `updated_at` is
    newer than…") misses deletes and late rows, until the analyst finds
    totals that no longer add up. Next quarter the platform team also wants
    the job on another engine.

    You keep a join up to date from its changes alone, and stack transforms
    into layers that pass only their changes along. Then you run the same
    checked plans on several engines and look at how the model treats
    doubles, time and text.

    ## Keeping a join up to date

    Incremental view maintenance computes the change to a result from the
    changes to its inputs. A source piped into a transform is a node.
    `node.refresh()` keeps the node up to date with update rules proved in
    Lean.

    Write the query once, as an Ibis transform. Pipe one source into it and
    pass the other by keyword. The sources here are in-memory tables
    (`StaticSource`, from `sverify.io`). Delta and Iceberg tables work the
    same way, and chapter 1 reads a Delta table.
    """)
    return


@app.cell
def _(pa, sv):
    from sverify.io import StaticSource

    def arrow_table(schema, rows):
        return pa.Table.from_pylist([dict(zip(schema.names, r)) for r in rows], schema=schema)

    orders = StaticSource(
        arrow_table(
            pa.schema({"id": pa.int64(), "customer": pa.string(), "amount": pa.int64()}),
            [(1, "ada", 30), (2, "bob", 5), (3, "ada", None)],
        ),
        name="orders",
    )
    customers = StaticSource(
        arrow_table(
            pa.schema({"name": pa.string(), "city": pa.string()}),
            [("ada", "Paris"), ("bob", "Oslo")],
        ),
        name="customers",
    )

    @sv.transform()
    def orders_with_city(o, c):
        return o.join(c, o.customer == c.name).select(o.id, c.city)

    view = orders.pipe(orders_with_city, c=customers)  # plans run on DuckDB
    view.refresh()
    view.to_pandas()
    return (
        StaticSource,
        arrow_table,
        customers,
        orders,
        orders_with_city,
        view,
    )


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    `orders.apply(sv.io.Changes(inserts=[...], deletes=[...]))` changes a
    source and gives it a new version. The next `view.refresh()` receives
    that change and updates the view from it. As a check, the same node is
    built again and refreshed, which computes its result from scratch. The
    button changes both tables at once, at random:
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    apply_batch = mo.ui.button(
        value=0, on_click=lambda n: n + 1, label="Apply a random batch of changes", kind="success"
    )
    apply_batch
    return (apply_batch,)


@app.cell(hide_code=True)
def _(apply_batch, customers, display, mo, orders, orders_with_city, sv, view):
    import random as _random

    def _rows(table):
        return sorted((tuple(r.values()) for r in table.to_pylist()), key=repr)

    def _batch(rng, source, make_row):
        current = _rows(source.table)
        deletes = rng.sample(current, k=min(len(current), rng.randint(0, 2)))
        changes = sv.io.Changes(
            inserts=[make_row(rng) for _ in range(rng.randint(0, 2))], deletes=deletes
        )
        source.apply(changes)
        return changes

    def _changes_table(ch, cols, title):
        rows = [list(r) for r in [*ch.inserts, *ch.deletes]]
        return display.table(rows, cols, [1] * len(ch.inserts) + [-1] * len(ch.deletes), title)

    _names = ["ada", "bob", "cy", None]
    _last, _report = None, None
    if apply_batch.value:
        _rng = _random.Random(apply_batch.value)
        _last = {
            "orders": _batch(
                _rng,
                orders,
                lambda r: (r.randint(1, 9), r.choice(_names), r.choice([None, 5, 30, 50])),
            ),
            "customers": _batch(
                _rng, customers, lambda r: (r.choice(_names), r.choice(["Paris", "Oslo", "Lima"]))
            ),
        }
        _report = view.refresh()

    _fresh = orders.pipe(orders_with_city, c=customers)
    _fresh.refresh()
    _maintained, _recomputed = _rows(view.to_arrow()), _rows(_fresh.to_arrow())
    _equal = _maintained == _recomputed
    mo.vstack(
        [
            mo.md("*Press the button to change both tables at once.*")
            if _last is None
            else mo.vstack(
                [
                    display.side_by_side(
                        _changes_table(
                            _last["orders"], ["id", "customer", "amount"], "changes to orders"
                        ),
                        _changes_table(
                            _last["customers"], ["name", "city"], "changes to customers"
                        ),
                    ),
                    mo.md(f"`view.refresh()` reports:\n\n```text\n{_report}\n```"),
                ]
            ),
            display.side_by_side(
                display.table(_maintained, ["id", "city"], title="maintained view"),
                display.table(_recomputed, ["id", "city"], title="recomputed from scratch"),
            ),
            mo.callout(
                mo.md(
                    f"After {apply_batch.value} batch(es) the maintained view "
                    + ("equals full recomputation" if _equal else "differs from it")
                    + ". Each batch runs the Lean-generated update plan on DuckDB as one query."
                ),
                kind="success" if _equal else "danger",
            ),
        ],
        gap=1,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ### What is maintained, and what is recomputed

    Some operators are maintained from their changes, and others recompute
    part or all of their result:

    * Maintained from their changes: filters, computed columns, inner joins
      (self-joins too), cross joins, semi and anti joins on equal keys,
      `UNION ALL`, `ORDER BY` and `DISTINCT`. So are `COUNT`, `SUM`, decimal
      `AVG`, `MIN` and `MAX` per group, and the exact `SUM` and `AVG` of
      doubles when no `MIN` or `MAX` sits beside them.
    * Recomputed in part: other aggregates, such as an integer `AVG` or a
      `SUM` of doubles beside a `MIN` or `MAX`, recompute only the groups a
      batch touches. Windows that share one `PARTITION BY` recompute the
      partitions it touches (for inputs without ties). Bounded `RANGE`
      frames recompute the frames it touches.
    * Recomputed and diffed on each refresh that changes an input: left
      joins, `LIMIT` and the rest. A left join's NULL-padded rows must be retracted when a match
      turns up later, and `LIMIT` depends on row order
      ([the guide](https://github.com/AlexanderNenninger/sverify/blob/main/docs/how-to-nodes.md#nodes-composing-storing-refreshing)).

    Contracts work on all of them, and the result is correct. A recomputed
    node costs a full run per refresh. `node.status()` says which kind of
    node you have:
    """)
    return


@app.cell(hide_code=True)
def _(customers, mo, orders, orders_with_city, sv):
    @sv.transform()
    def first_two(o):
        return o.limit(2)

    @sv.transform()
    def located(o, c):
        return o.left_join(c, o.customer == c.name).select(o.id, c.city)

    @sv.transform()
    def distinct_orders(o):
        return o.distinct()

    @sv.transform()
    def totals(o):
        return o.group_by("customer").aggregate(total=o.amount.sum())

    KINDS = {
        "the inner join above": lambda: orders.pipe(orders_with_city, c=customers),
        "orders.limit(2)": lambda: orders.pipe(first_two),
        "a left join": lambda: orders.pipe(located, c=customers),
        "orders.distinct()": lambda: orders.pipe(distinct_orders),
        "total amount per customer": lambda: orders.pipe(totals),
    }
    kind = mo.ui.dropdown(list(KINDS), value="a left join", label="query")
    kind
    return KINDS, kind, located


@app.cell(hide_code=True)
def _(KINDS, kind, mo):
    _node = KINDS[kind.value]()
    _node.refresh()
    _status = _node.status()
    mo.callout(
        mo.md(f"`node.status()`: {_status}"),
        kind="info" if _status.nodes[0].recomputed else "success",
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    A recomputed node's change, the difference between its new and its old
    result, still flows to the nodes that read it. The view is a table like
    any other. `view.table` is an Ibis table to query further, and
    `to_arrow()`, `to_polars()` and `to_pandas()` return its rows. Nodes
    are built from Ibis transforms, or from a SQL string with `sv.sql(query)`
    ([the guide](https://github.com/AlexanderNenninger/sverify/blob/main/docs/how-to-nodes.md#nodes-composing-storing-refreshing)).

    ### Delta rules in brief

    Every row carries a weight: `+1` for an inserted row and `-1` for a
    deleted one. An update is a delete plus an insert. A table with
    weights is a Z-set, and adding a batch of changes means summing the
    weights per row. Filter and project treat each row on its own, so
    their change is the same query run on the changes only (theorem
    `Rel.zeval_add`).

    A join pairs rows from two tables. If both change, the new result has
    four kinds of pairs:

    | | old customers `B` | new customers `ΔB` |
    |:---|:---|:---|
    | old orders `A` | `A × B`: in the old result | `A × ΔB`: new |
    | new orders `ΔA` | `ΔA × B`: new | `ΔA × ΔB`: new |

    The change to the join is `ΔA × B + ΔA × ΔB + A × ΔB`. Hand-written
    pipelines often forget the corner term, `ΔA × ΔB`. Apply these changes,
    with the corner term on and off:

    * to the orders, "delete order 1, update order 2 from 5 to 20, insert
      order 4";
    * to the customers, "insert `cy`, delete `bob`".
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    include_corner = mo.ui.switch(value=True, label="include the ΔA × ΔB term")
    include_corner
    return (include_corner,)


@app.cell(hide_code=True)
def _(display, include_corner, mo):
    # A small mirror of analysis/Sverify/Analysis/Incremental.lean: Z-sets are lists of (row, weight).
    def z_lift(rows):
        return [(r, 1) for r in rows]

    def z_join(a, b):
        # orders.customer ($1) = customers.name ($3); NULL never matches
        return [(x + y, w * v) for x, w in a for y, v in b if x[1] is not None and x[1] == y[0]]

    def consolidate(z):
        totals = {}
        for r, w in z:
            totals[tuple(r)] = totals.get(tuple(r), 0) + w
        return sorted(((list(r), w) for r, w in totals.items() if w != 0), key=repr)

    _A = z_lift([[1, "ada", 30], [2, "bob", 5], [3, "ada", None]])
    _dA = [
        ([1, "ada", 30], -1),
        ([2, "bob", 5], -1),
        ([2, "bob", 20], +1),
        ([4, "cy", 50], +1),
    ]
    _B = z_lift([["ada", "Paris"], ["bob", "Oslo"]])
    _dB = [(["cy", "Lima"], +1), (["bob", "Oslo"], -1)]
    _delta = z_join(_dA, _B) + z_join(_A, _dB) + (z_join(_dA, _dB) if include_corner.value else [])
    _incremental = consolidate(z_join(_A, _B) + _delta)
    _recomputed = consolidate(z_join(_A + _dA, _B + _dB))
    _cols = ["id", "customer", "amount", "name", "city"]
    mo.vstack(
        [
            display.side_by_side(
                display.zset(_incremental, _cols, "incremental (old join + delta)"),
                display.zset(_recomputed, _cols, "recomputed from scratch"),
            ),
            display.verdict(
                _incremental == _recomputed,
                "Equal.",
                "Different: rows are missing or have the wrong weight.",
            ),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    With the switch off, the pair "order 4 and customer `cy`" is missing.
    Both are new, and only the corner term produces their pair. Phantom
    `bob` rows appear too, one with weight `-1`. The updated order 2 was
    paired with the old `bob`, and only the corner term cancels that
    pairing with `bob`'s deletion.

    Lean proves the full rule once. `Rel.delta` generates the update plan,
    an ordinary plan that reads the old tables and the change tables.
    `Rel.delta_correct` proves that the update plan computes exactly the
    change. Any engine can run it. In the view's update plan,
    `orders$delta` and `customers$delta` are the change tables, with a
    trailing `__weight` column. Old tables get weight 1, and the join
    multiplies weights
    ([how it works](https://github.com/AlexanderNenninger/sverify/blob/main/docs/how-it-works.md)).
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    When a node is built, `substrait-check --delta` writes its update plan
    (`Rel.delta`). The plan encodes each row's weight as the `__weight`
    column (`Rel.weighted`, with `Rel.weighted_eval` covering an ordinary
    engine). On each refresh, sverify registers the change tables and runs
    the plan as one query. Then it sums the weights per row and merges the result into the view.
    A batch is computed completely before anything is replaced, so a
    failure changes nothing.

    The source refuses a change that can't happen, such as deleting a row
    that doesn't exist. Neither the source nor the view moves:
    """)
    return


@app.cell
def _(mo, orders, sv, view):
    _before = orders.version, view.versions
    try:
        orders.apply(sv.io.Changes(inserts=[(7, "ada", 70)], deletes=[(99, "nobody", 1)]))
    except ValueError as _e:
        _err = _e
    mo.callout(
        mo.md(
            f"`ValueError`: {_err}. `orders` is still at version {orders.version}, "
            f"and the view still reflects {view.versions}: "
            f"{(orders.version, view.versions) == _before}."
        ),
        kind="warn",
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The theorems cover the Lean model. Randomized tests cover the rest: the
    JSON translation, the Python glue and the engine. The tests generate
    random tables and batches with NULLs and duplicates. After every batch
    they compare the maintained view with a recompute, as the button does.
    `view.refresh(audit=True)` runs the same comparison in production. It
    raises `AuditError` (from `sverify.errors`) before applying a wrong
    batch.

    ## Pipelines

    Real pipelines are layered: cleaned tables feed joined tables, which
    feed reports. In sverify each layer is a transform piped from the one
    below, so the code reads in the order the data flows.
    `orders.pipe(paid).pipe(doubled)` is the same node as
    `doubled(paid(orders))`. The other inputs of a layer come by keyword.

    Without a `.write` in between, transforms fuse into one plan,
    maintained as one incremental view. `.write(sink)` stores a layer. The
    layers above read the stored table as a versioned source, through its
    change feed. An intermediate result is computed once and shared, and
    only changes flow through the layers. The base layer carries the
    contracts of chapter 4, and their guarantees hold in every state.
    """)
    return


@app.cell
def _(pa, StaticSource, arrow_table, sv):
    import tempfile
    from pathlib import Path

    from ibis import _
    from sverify.io import DeltaSink

    lake = Path(tempfile.mkdtemp())  # a local "lake"; any Delta URI works, with storage_options

    @sv.transform(
        requires={"orders": [_.amount >= 0, _.amount < 1_000_000_000, sv.unique("id")]},
        ensures=[_.amount >= 0, _.amount < 1_000_000_000, _.amount.notnull(), sv.unique("id")],
    )
    def paid(orders):
        return orders.filter(orders.amount.notnull())

    @sv.transform(
        requires={"t": [_.amount >= 0, _.amount < 1_000_000_000, _.amount.notnull()]},
        ensures=[_.doubled >= 0, _.doubled.notnull()],
    )
    def doubled(t):
        return t.select(t.id, t.customer, doubled=t.amount * 2)

    @sv.transform(requires={"base": [_.doubled.notnull()]}, ensures=[_.doubled.notnull()])
    def cities(base, customers):
        return base.join(customers, base.customer == customers.name).select("id", "city", "doubled")

    @sv.transform()
    def locations(base, customers):
        return base.left_join(customers, base.customer == customers.name).select("id", "city")

    feed = StaticSource(
        arrow_table(
            pa.schema({"id": pa.int64(), "customer": pa.string(), "amount": pa.int64()}),
            [(1, "ada", 30), (2, "bob", 5), (3, "cy", 0)],
        ),
        name="orders",
    )
    directory = StaticSource(
        arrow_table(
            pa.schema({"name": pa.string(), "city": pa.string()}),
            [("ada", "Paris"), ("cy", "Lima")],
        ),
        name="customers",
    )

    base = feed.pipe(paid).pipe(doubled).write(DeltaSink(str(lake / "base")))
    by_city = base.pipe(cities, customers=directory)
    by_location = base.pipe(locations, customers=directory)
    monday = sv.group(by_city, by_location)
    print(monday.refresh())
    return (
        base,
        by_city,
        by_location,
        cities,
        directory,
        feed,
        lake,
        monday,
    )


@app.cell(hide_code=True)
def _(mo):
    mo.mermaid(
        """
        graph BT
          O["orders"] --> B["base (Delta table)<br/>orders.pipe(paid).pipe(doubled), one fused plan"]
          B --> C["cities<br/>inner join customers"]
          B --> L["locations<br/>left join customers<br/>(recomputed)"]
          K["customers"] --> C
          K --> L
          style B fill:#d4f4dd,stroke:#2e8b57
        """
    )
    return


@app.cell(hide_code=True)
def _(base, mo, monday):
    mo.md(
        "* `paid` and `doubled` have no `.write` between them, so they fuse into "
        "one plan. `.write(DeltaSink(...))` stores the result as `base`. `cities` and "
        "`locations` read `base`'s Delta table.\n"
        "* A contracted transform piped from a stored node builds on what that node's "
        "plan proved, as in a direct composition. `cities` requires "
        "`_.doubled.notnull()` of `base`, and `doubled` guarantees it. Lean proves it "
        "once, when the node is built, and the data is never checked. A precondition "
        "`base` doesn't guarantee raises `CompositionError` right there.\n"
        "* `sv.group(by_city, by_location)` refreshes both reports against the same "
        "source versions. `base` is refreshed and written once for the two of them, "
        "upstream first. Its first refresh checked `paid`'s preconditions on all of "
        "`orders` (the `requires … (checked on data)` lines above).\n"
        "* `locations` is a left join, so a refresh that changes an input recomputes and diffs it. "
        f"`status()` says so:\n\n```text\n{monday.status()}\n{base.status()}\n```"
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    Feed the pipeline with the buttons. The first button changes `orders`
    and `customers`; the other two change `orders` only. Each refreshes both
    reports with `audit=True`, so every batch is also compared with a
    recompute before it is applied. The first button is valid. The other two
    each insert an order that breaks a precondition of `paid`; the demo then
    deletes that order from the feed again, so `customers` stays as it was.
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    good = mo.ui.button(
        value=0, on_click=lambda n: n + 1, label="New orders and a new customer", kind="success"
    )
    dup = mo.ui.button(
        value=0,
        on_click=lambda n: n + 1,
        label="Insert an order with an existing id",
        kind="danger",
    )
    neg = mo.ui.button(
        value=0,
        on_click=lambda n: n + 1,
        label="Insert an order with a negative amount",
        kind="danger",
    )
    mo.hstack([good, dup, neg], justify="start")
    return dup, good, neg


@app.cell(hide_code=True)
def _():
    # Button presses applied so far, and what the last one did.
    presses = {"good": 0, "dup": 0, "neg": 0, "last": None}
    return (presses,)


@app.cell(hide_code=True)
def _(directory, dup, feed, good, monday, neg, presses, sv):
    from sverify.errors import PreconditionError

    _cities = ["Oslo", "Rome", "Lima", "Paris"]

    def _try(kind, changes):
        feed.apply(changes["orders"])
        if "customers" in changes:
            directory.apply(changes["customers"])
        try:
            presses["last"] = (kind, str(monday.refresh(audit=True)))
        except PreconditionError as e:
            presses["last"] = (kind, e)
            # The demo takes the bad order out of the feed again, so the
            # next batch can go through.
            feed.apply(sv.io.Changes(deletes=changes["orders"].inserts))

    while presses["good"] < good.value:
        _i = presses["good"]
        _try(
            "good",
            {
                "orders": sv.io.Changes(
                    inserts=[(10 + _i, "bob", 3 * _i), (1000 + _i, f"new{_i}", 7)]
                ),
                "customers": sv.io.Changes(inserts=[(f"new{_i}", _cities[_i % 4])]),
            },
        )
        presses["good"] += 1
    while presses["dup"] < dup.value:
        _try("dup", {"orders": sv.io.Changes(inserts=[(1, "dee", 4)])})
        presses["dup"] += 1
    while presses["neg"] < neg.value:
        _try("neg", {"orders": sv.io.Changes(inserts=[(99, "eve", -5)])})
        presses["neg"] += 1
    state = (presses["good"], presses["dup"], presses["neg"])
    return (state,)


@app.cell(hide_code=True)
def _(base, by_city, by_location, display, mo, presses, state):
    _ = state
    _last = presses["last"]
    if _last is None:
        _msg = mo.md("*Press a button.*")
    elif isinstance(_last[1], str):
        _msg = mo.vstack(
            [
                mo.callout(
                    mo.md("The batch reached every layer, and the audit found no difference."),
                    kind="success",
                ),
                mo.md(f"`refresh(audit=True)` reports:\n\n```text\n{_last[1]}\n```"),
            ]
        )
    else:
        _msg = mo.callout(
            mo.md(
                f"`PreconditionError`: {_last[1]}. The refresh was refused. No layer "
                "changed, and nothing was written."
            ),
            kind="danger",
        )

    def _rows(node):
        return sorted((tuple(r.values()) for r in node.to_arrow().to_pylist()), key=repr)

    mo.vstack(
        [
            _msg,
            display.side_by_side(
                *[
                    display.table(_rows(n), list(n.schema), title=n.name)
                    for n in [base, by_city, by_location]
                ]
            ),
        ],
        gap=1,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ### When the data breaks the contract

    A refused batch stops the report until someone fixes the feed. For a
    few bad rows among thousands, you may rather set them aside and let the
    rest through. Set `on_violation="quarantine"` on the transform (or on
    the source). The refresh then sets aside the rows that break a
    precondition, with the reason, and the node runs on the others
    ([quarantine and hold](https://github.com/AlexanderNenninger/sverify/blob/main/docs/how-to-quarantine.md#bad-rows-quarantine-and-hold)).

    A row is set aside when a row condition is not TRUE on it, or when
    another, different row shares its key. Both rows of a conflicting `id`
    go, so the rule needs no order between them. An exact copy of a row is a
    redelivery: one copy stays and the extra one goes. A row that a row
    condition removed first never counts toward a key. A row cap such as
    `sv.max_rows(2)` cannot name rows, so a batch that breaks it is held. Every precondition holds on the rows
    that stay (`Catalog.kept_sound` in
    [`Quarantine.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Quarantine.lean)),
    so `paid`'s proof holds as before.

    Feed a Delta table an order with a negative amount and one with an id
    that exists already:
    """)
    return


@app.cell
def _(lake, pa, sv):
    from deltalake import write_deltalake as _write
    from ibis import _
    from sverify.io import DeltaSink as _DeltaSink
    from sverify.io import DeltaSource

    _orders_uri = str(lake / "raw_orders")
    _write(
        _orders_uri,
        pa.table({"id": [1, 2, 3], "customer": ["ada", "bob", "cy"], "amount": [30, 5, 0]}),
        configuration={"delta.enableChangeDataFeed": "true"},
    )

    @sv.transform(
        requires={"orders": [_.amount >= 0, sv.unique("id")]},
        ensures=[_.amount >= 0, sv.unique("id")],
        on_violation="quarantine",
    )
    def clean(orders):
        return orders.select("id", "customer", "amount")

    clean_orders = DeltaSource(_orders_uri, name="orders").pipe(clean)
    clean_orders = clean_orders.write(_DeltaSink(str(lake / "clean")))
    clean_orders.refresh()
    _write(
        _orders_uri,
        pa.table({"id": [4, 5, 2], "customer": ["dee", "eve", "fay"], "amount": [12, -5, 9]}),
        mode="append",
    )
    flagged = clean_orders.refresh()
    print(flagged.summary())
    return clean_orders, flagged


@app.cell(hide_code=True)
def _(clean_orders, flagged, mo):
    mo.md(
        f"The refresh completed (`outcome` is `{flagged.outcome!r}`). Order 4 went "
        "through. Order 5 breaks `amount >= 0`. Order 2 is now on two rows, so both "
        "copies are set aside until the feed says which is right. That includes the "
        "copy `clean` held before. The rows sit in `clean_quarantine`, a Delta table "
        "next to the sink, with the reason and the source version. "
        "`clean_orders.quarantined()` returns them. A scheduled job posts "
        "`flagged.alert()` to whoever is on call, for example as a GitHub issue:\n\n"
        f"{flagged.alert()}\n\n"
        f"`clean` now holds:\n\n```text\n{clean_orders.to_pandas().sort_values('id')}\n```"
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The fix comes from upstream: the feed deletes the wrong order 2 and
    corrects the amount of order 5. The next refresh releases the rows set
    aside, and they flow into `clean` and everything that reads it:
    """)
    return


@app.cell
def _(clean_orders, lake):
    from deltalake import DeltaTable as _DeltaTable

    _dt = _DeltaTable(str(lake / "raw_orders"))
    _dt.delete("id = 2 AND customer = 'fay'")
    _DeltaTable(str(lake / "raw_orders")).update(updates={"amount": "5"}, predicate="id = 5")
    fixed = clean_orders.refresh()
    print(fixed.summary())
    print(fixed.outcome, len(clean_orders.quarantined()))
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    `on_violation="hold"` holds the node at its versions. The refresh
    commits nothing for the batch, says why (`outcome` is `"held"`), and
    reads the batch again next time. The default, `"error"`, is what the
    buttons above do.

    A change to the schema breaks a contract in another way. Say a feed
    declares `id` NOT NULL, and a transform `keyed` ensures `id.notnull()`
    from that schema. The feed's owner lets `id` be NULL, and the next
    version has an order without one. `keyed` was proved with `id` NOT NULL,
    so the refresh refuses. The
    message names the column, the version and the contract:
    """)
    return


@app.cell
def _(lake, pa):
    import sverify as _sv
    from deltalake import write_deltalake as _write2
    from ibis import _ as _d
    from sverify.errors import SchemaError
    from sverify.io import DeltaSource as _DeltaSource

    _uri = str(lake / "events")
    _strict = pa.schema(
        [
            pa.field("id", pa.int64(), nullable=False),
            ("customer", pa.string()),
            ("amount", pa.int64()),
        ]
    )
    _write2(_uri, pa.Table.from_pylist([{"id": 1, "customer": "ada", "amount": 30}], _strict))

    @_sv.transform(requires={"orders": [_d.amount >= 0]}, ensures=[_d.id.notnull()])
    def keyed(orders):
        return orders.select("id", "amount")

    _node = _DeltaSource(_uri, name="orders").pipe(keyed)
    _node.refresh()
    _loose = pa.schema([("id", pa.int64()), ("customer", pa.string()), ("amount", pa.int64())])
    _write2(
        _uri,
        pa.Table.from_pylist(
            [
                {"id": 1, "customer": "ada", "amount": 30},
                {"id": None, "customer": "bob", "amount": 4},
            ],
            _loose,
        ),
        mode="overwrite",
        schema_mode="overwrite",
    )
    try:
        _node.refresh()
    except SchemaError as _e:
        print(f"SchemaError: {_e}")
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ### Why the guarantees survive every batch

    Whoever reads `base` relies on its guarantees on the hundredth batch as
    on the first. `paid`'s preconditions were checked on all of `orders`
    once, on the first refresh. After that only the batch is checked:

    * row conditions (`amount >= 0`) on the inserted rows;
    * keys (`unique(id)`) among the inserted rows and against the keys of
      the rows the batch keeps.

    Theorem `Spec.update` in
    [`Compose.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Compose.lean)
    says a table's contract survives a batch under exactly these checks.
    `Triple.maintained` says a contracted view's guarantees then hold in
    the new state. So `base` satisfies `doubled ≥ 0` and is non-NULL after
    every batch, without re-checking the whole table. The Delta table
    `base` is written to records those guarantees with every version, for
    the layers that read it.

    `Rel.chain_sound` (DBSP's chain rule) covers the layering. Say a view
    reads another view's stored result and gets that view's change as its
    change table. Its own update plan is still correct. For a recomputed
    view, `ZSet.diff_correct` shows that `new − old` is a valid change to
    pass on. Each refresh brings the layers up to date upstream first and
    writes every stored node once per state. After a restart, build the
    same nodes and refresh. Each stored node resumes from its table when
    the plan and the source versions match.

    ### Your own source and sink

    Say the customers don't live in the lake. The CRM team has an API that
    returns the customers who signed up after a given time. Finance wants
    the city report as a Parquet file on their share. A source you write is
    one method, `read(since)`, which returns the new rows and a cursor for
    the next read. A sink is one method, `write(change)`, which stores what
    a refresh hands it. Sverify numbers the reads as versions and works out
    what changed. It also checks the preconditions and decides when a state
    needs writing.

    Read the CRM with `from_query`, which keeps a high-water mark on a
    column. Write the report with a sink that keeps the contract next to the
    file, so a restarted job knows what it already wrote. The sink writes
    the file first. A write that stops between the two leaves the new file
    beside the older contract, and the next refresh writes the state again:
    """)
    return


@app.cell
def _(base, cities, lake, pa):
    import pyarrow.parquet as pq
    from sverify.io import Contract, Sink, from_query

    crm_signups = [
        {"name": "ada", "city": "Paris", "signed_up": 1},
        {"name": "cy", "city": "Lima", "signed_up": 2},
    ]

    def signed_up_after(since):
        """The CRM's API: customers who signed up after `since`."""
        return pa.Table.from_pylist(
            [c for c in crm_signups if since is None or c["signed_up"] > since]
        )

    class ParquetFile(Sink):
        """The report as a Parquet file, with its contract next to it."""

        def __init__(self, path):
            super().__init__(path.stem, location=str(path))
            self.path, self.record = path, path.with_suffix(".contract.json")

        def contract(self, version=None):
            if not self.record.exists():
                return None
            return Contract.from_json(self.record.read_text())

        def write(self, change):
            # The old contract goes first: after a crash between the two writes
            # there is none, and the next refresh writes the whole file.
            self.record.unlink(missing_ok=True)
            pq.write_table(change.table, self.path)
            # The new contract goes last and whole: a partial file would fail
            # every `contract()`.
            tmp = self.record.with_suffix(".tmp")
            tmp.write_text(change.contract.to_json())
            tmp.replace(self.record)

    crm = from_query(signed_up_after, cursor_on="signed_up", name="crm")
    report = base.pipe(cities, customers=crm).write(ParquetFile(lake / "city_report.parquet"))
    print(report.refresh())

    crm_signups.append({"name": "bob", "city": "Oslo", "signed_up": 3})
    print(report.refresh())
    return crm_signups, report


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The first refresh read the CRM in full as version 1 and wrote the file.
    The second read only bob, as version 2. The report says what that read
    rests on: customers only arrive with a greater `signed_up`. That is the
    watermark job's assumption from chapter 1, and it can break. A sign-up
    the CRM records late, with an earlier time, falls below the cursor and
    is never read.

    Record one such sign-up and audit. The audit reads the source again in
    full up to the cursor and compares it with what the batches built:
    """)
    return


@app.cell
def _(crm_signups, report):
    from sverify.errors import AuditError

    crm_signups.append({"name": "dee", "city": "Rome", "signed_up": 2})  # late
    print(report.refresh())  # nothing new above the cursor: dee is missed
    try:
        report.refresh(audit=True)
    except AuditError as e:
        print(f"AuditError: {e}")
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The plain refresh saw nothing new. The audit caught the row the cursor
    skipped, and applied nothing. A source can promise no more than its
    reads do. Give it an `assumes=` that says what its batches rely on, and
    audit now and then.

    The rest of the toolkit is in `sverify.io`:

    * `from_frame(fn, name="orders")` reads the whole table on every refresh and diffs it
      against the last read, so the change is exact and nothing is assumed.
      `from_files(path, name="orders")` reads the files that are new in a directory.
      Subclass `Source` for anything else. A batch can be a whole table
      (`kind="snapshot"`) or rows added and removed (`kind="changes"`).
    * A sink's `write` gets a `SinkChange` with the contract to record.
      The change is the rows added and removed since the last write, or the
      whole table on the first. `contract()` reads that contract back, so
      each state is written once even across restarts. Without
      `contract()`, sverify remembers for the life of the process.
      `sink_from(fn, name="orders")` hands the whole table to a function.
    * These sources have no metadata, so preconditions on them are checked
      on the rows. They keep the table in memory. A restarted job reads
      them again. A source that can restore its table as of a recorded
      cursor (`from_query` does) resumes at the version its sink recorded,
      as does one whose first read has the digest the sink recorded. Any
      other numbers its versions above the ones its sinks recorded. A table
      format with statistics and a change feed
      implements the full `VersionedSource` protocol, as Delta and Iceberg
      do.
    * `Storage` holds object store options, or a function that fetches
      fresh ones, shared by every table that needs them.

    ## Engines and SQL

    A proof is about the Lean model. Whether an engine computes what the
    model says is a separate question. Engines disagree about NULL join
    keys, NaN, integer overflow, the rounding of integer division and the
    order of ties. Each plan comes from one of two producers: the vendored
    Ibis producer, or sverify's lift of DuckDB's SQL (SQLGlot) for SQL strings.

    Three engines run plans, each with a profile of its own: DuckDB (the
    default), Polars on its streaming engine and Spark 4.3. Sverify writes
    DuckDB, Spark and Snowflake SQL. Snowflake runs the SQL sverify writes;
    its profile comes after 1.0, in a plugin out of tree.
    [The engines](https://github.com/AlexanderNenninger/sverify/blob/main/docs/stability.md#engines) has the details.

    Lean's portable profile is the portable semantics, one of the
    [profiles that refine the core](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#terminology).
    The tests use DuckDB as their default oracle. DuckDB, Polars and Spark
    are characterized fact by fact, each fact with its evidence
    ([the ledgers](https://alexandernenninger.github.io/sverify/ledgers/)). DuckDB, Polars and Spark run Lean's
    written form of the plan. Their translators spell out the portable profile's
    semantics, whatever the engine's defaults
    ([what a proved run covers](https://github.com/AlexanderNenninger/sverify/blob/main/docs/trusted-base.md#what-a-proved-engine-run-covers)).

    Line the engines up. Pick a query: `sv.verify` checks it once, and
    `report.run(con, engine)` runs the same checked plan on each engine:
    """)
    return


@app.cell
def _(ibis, math, sv):
    from sverify.engines import ENGINES

    T_SCHEMA = ibis.schema({"k": "string", "qty": "int64", "v": "float64"})
    U_SCHEMA = ibis.schema({"k": "string", "label": "string"})
    T_ROWS = [("a", 7, 1.5), ("b", -7, math.nan), (None, 2, 0.0), ("a", 2**63 - 1, None)]
    U_ROWS = [("a", "alpha"), (None, "nothing"), ("b", "beta")]

    con = sv.connect()
    con.create("t", T_SCHEMA, T_ROWS)
    con.create("u", U_SCHEMA, U_ROWS)
    return (
        ENGINES,
        T_ROWS,
        T_SCHEMA,
        U_ROWS,
        U_SCHEMA,
        con,
    )


@app.cell(hide_code=True)
def _(con, display):
    display.side_by_side(
        display.table(con.rows("t"), ["k", "qty", "v"], title="t"),
        display.table(con.rows("u"), ["k", "label"], title="u"),
    )
    return


@app.cell(hide_code=True)
def _(mo):
    query = mo.ui.dropdown(
        {
            "join on a key that can be NULL": "select t.k, t.qty, u.label from t join u on t.k = u.k",
            "integer division (truncates)": "select qty, qty // 2 as half, qty % 2 as rest from t where qty < 100",
            "doubles: NaN": "select v, v > 0 as positive, v = 0.0 as is_zero from t",
            "qty + 1 (MAX overflows)": "select qty + 1 as next from t",
        },
        value="join on a key that can be NULL",
        label="query",
    )
    query
    return (query,)


@app.cell(hide_code=True)
def _(ENGINES, con, display, mo, query, sv):
    _report = sv.verify(query.value, tables={"t": con.table("t"), "u": con.table("u")})
    _panels, _results = [], {}
    for _engine in ENGINES:
        try:
            _t = _report.run(con, _engine)
            _results[_engine] = sorted(repr(tuple(r.values())) for r in _t.to_pylist())
            _panels.append(display.arrow(_t, title=_engine))
        except Exception as _e:
            _panels.append(
                mo.vstack(
                    [
                        mo.md(_engine),
                        mo.callout(
                            mo.md(f"`{type(_e).__name__}`: {str(_e).splitlines()[0][:120]}"),
                            kind="danger",
                        ),
                    ]
                )
            )
    _same = len({repr(r) for r in _results.values()}) == 1 and len(_results) == len(ENGINES)
    mo.vstack(
        [
            mo.md(f"```sql\n{query.value}\n```"),
            display.side_by_side(*_panels),
            mo.callout(
                mo.md(
                    "The engines agree." if _same else "The engines disagree, or refuse; see below."
                ),
                kind="success" if _same else "warn",
            ),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    What to look for:

    * NULL join keys never match, because `NULL = NULL` is not TRUE. Each
      translator says so explicitly.
    * Integer division truncates toward zero, as in DuckDB's `//` and in
      Lean (`-7 // 2 = -3`). Polars' own `//` floors to `-4`, so its
      translator truncates.
    * NaN is one value, equal to itself and above every number, so
      `NaN > 0` is TRUE. The next section covers doubles.
    * `qty + 1` on the largest integer is where engines differ most:
      Polars' own `+` wraps around to the smallest integer. An integer that
      leaves its declared width is an error. `verify` reports the error
      beforehand with the bound to declare, so no engine runs the plan.

    ### Choosing the engine for a node

    A node doesn't fix its engine. The plan is the same everywhere, and
    `node.refresh(engine="polars")` picks where it runs. The engine can
    also be `"spark"` or a Spark session, and DuckDB in memory is the
    default. A node keeps its state between refreshes, so the next refresh
    may use another engine. Contracts checked on data take `engine=` too:
    `@sv.transform(ensures=[...], on_unproved="check", check_engine="duckdb")`.

    Refresh a fresh node of the NULL-key join on each engine:
    """)
    return


@app.cell
def _(ENGINES, StaticSource, T_ROWS, T_SCHEMA, U_ROWS, U_SCHEMA, pa, sv):
    def _source(schema, rows, name):
        _arrow = schema.to_pyarrow()
        return StaticSource(
            pa.Table.from_pylist([dict(zip(_arrow.names, r)) for r in rows], schema=_arrow),
            name=name,
        )

    _t, _u = _source(T_SCHEMA, T_ROWS, "t"), _source(U_SCHEMA, U_ROWS, "u")

    @sv.transform()
    def labelled(t, u):
        return t.join(u, t.k == u.k).select(t.k, t.qty, u.label)

    by_engine = {}
    for _engine in ENGINES:
        _node = _t.pipe(labelled, u=_u)
        _node.refresh(engine=_engine)
        by_engine[_engine] = sorted(tuple(r.values()) for r in _node.to_arrow().to_pylist())
    by_engine
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    Every engine returns the same rows, and the NULL key matches nothing.

    ### Splitting a plan into shards

    When a table outgrows one machine, its rows live in pieces, and the plan
    has to run piece by piece. `sverify.engines.run_sharded` asks the
    checker how the plan splits: what each shard computes, and how the
    parts combine into the plan's result on all the rows
    (`Rel.shardSplit_sound`). `run_sharded` runs each shard on Polars, in
    threads of this process. It refuses a plan whose result would depend on the split.

    Total each meter's readings, kept in two regions:
    """)
    return


@app.cell
def _(pa, sv):
    from sverify.engines import run_sharded
    from sverify.engines.plan import substrait_json

    def _readings(rows):
        return pa.table(
            {
                "meter": pa.array([m for m, _, _ in rows], pa.int64()),
                "wh": pa.array([w for _, w, _ in rows], pa.int64()),
                "kwh": pa.array([k for _, _, k in rows], pa.float64()),
            }
        )

    regions = [
        {"readings": _readings([(1, 120, 0.12), (2, 300, 0.3), (1, 80, 0.08)])},
        {"readings": _readings([(2, 50, 0.05), (3, 10, 0.01)])},
    ]
    _con = sv.connect()
    _con.create("readings", regions[0]["readings"].schema)
    wh_plan = substrait_json(_con, "SELECT meter, SUM(wh) AS wh FROM readings GROUP BY meter")
    kwh_plan = substrait_json(_con, "SELECT meter, SUM(kwh) AS kwh FROM readings GROUP BY meter")
    _wh = run_sharded(wh_plan, regions)
    sorted(_wh.to_pylist(), key=lambda r: r["meter"])
    return kwh_plan, regions, run_sharded


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    An integer sum splits exactly: each region sums its meters, and the
    parts add up. A sum of doubles doesn't split exactly. Each region
    rounds its partial sum, and the rounding depends on which rows land
    where. The plan is refused, and the refusal names the way through:
    """)
    return


@app.cell
def _(kwh_plan, regions, run_sharded):
    try:
        run_sharded(kwh_plan, regions)
    except ValueError as _e:
        print(f"{type(_e).__name__}: {_e}")
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    With `reproducible=sv.equivalent(floats="plan")`, you accept doubles
    within the bound the proof gives for this split
    (`StdModel.sharded_near`). `tolerance=True` reports the bound per row:
    """)
    return


@app.cell
def _(kwh_plan, regions, run_sharded, sv):
    _kwh = run_sharded(
        kwh_plan,
        regions,
        reproducible=sv.equivalent(floats="plan"),
        tolerance=True,
    )
    assert _kwh.rows_exact
    {
        "kwh": _kwh.table.sort_by("meter").to_pylist(),
        "within": _kwh.tolerance["kwh"],
    }
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    Each meter's total is within a few units of 10⁻¹⁶ of the sum over all
    the rows at once, and the bound comes with the result.

    ### Routes: how a proof reaches an engine

    A proof is about the plan under one semantics, the portable semantics by default.
    `report.run(con, engine, route="auto")` and
    `node.refresh(engine=..., route="auto")` choose how the proof reaches
    the engine. Where nothing reaches it, they refuse the plan with the
    reason
    ([how a route is chosen](https://github.com/AlexanderNenninger/sverify/blob/main/docs/verifying.md)).
    The route names the plan's class on the engine:

    * `exact`: every result the engine's model gives, the portable semantics allows;
    * `observed`: equal under lenses the postcondition states, a float
      tolerance included;
    * `shim`: after a fix whose lowering is proved;
    * `refused`.

    Before the plan runs, its preconditions are checked on the data. Take
    the join to Polars:
    """)
    return


@app.cell
def _(con, mo, sv):
    _t, _u = con.table("t"), con.table("u")
    _routed = sv.verify(_t.join(_u, _t.k == _u.k).select(_t.k, _t.qty, _u.label))
    _routed.run(con, "polars", route="auto")
    mo.md(f"Route on Polars: {_routed.routes['polars']}")
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The portable semantics isn't the only semantics to prove a plan under. With
    `semantics="polars"`, sverify also gives the verdict under the Polars rules,
    the ones your Polars run follows, as `report.meaning`. The rest of the
    report is the portable one, so a run on Polars takes the `translated`
    route. The `native` route, where the engine runs its own operations
    without a shim, is for `semantics="duckdb"` on DuckDB. A native run on
    DuckDB is refused here, since the plan wasn't verified under DuckDB's rules:
    """)
    return


@app.cell
def _(con, mo, sv):
    from sverify.errors import RouteError

    _t, _u = con.table("t"), con.table("u")
    _own = sv.verify(_t.join(_u, _t.k == _u.k).select(_t.k, _t.qty, _u.label), semantics="polars")
    _own.run(con, "polars", route="auto")
    try:
        _own.run(con, "duckdb", route="native")
    except RouteError as _e:
        _refusal = f"`{type(_e).__name__}`: {_e}"
    else:
        raise AssertionError("a native run needs the proof under the engine's own rules")
    mo.md(f"Route on Polars: {_own.routes['polars']}\n\nAn explicit route on DuckDB: {_refusal}")
    return (RouteError,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    An explicit `route=` is taken or refused, never replaced by another.
    The refusal names the semantics it needs and what to do. Here that is
    `route="auto"`, which tries every route.
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    A stored node also needs a rerun to reproduce its result, since its sink
    commits each epoch (the sum of its sources' versions) once. The sink states what reproducing means:

    * exact bits, with `reproducible=sv.equivalent()`;
    * doubles within a tolerance, with
      `DeltaSink(uri, reproducible=sv.equivalent(floats=sv.within(abs=1e-6)))`.
      That suits a `SUM` of doubles, which Polars's streaming engine may add
      in another order each run.

    A refresh whose route cannot meet that is refused. Store the same sum
    of doubles twice, once asking for exact bits and once for a tolerance:
    """)
    return


@app.cell
def _(RouteError, lake, mo, pa, sv):
    from ibis import _
    from sverify.io import DeltaSink as _Sink
    from sverify.io import StaticSource as _Source

    _readings = _Source(pa.table({"k": [1, 2, 2], "x": [0.1, 0.2, 0.3]}), name="readings")

    @sv.transform(
        requires={"readings": [_.x.between(-1000, 1000), sv.max_rows(1000)]},
        ensures=[sv.equivalent(floats=sv.within(abs=1e-6))],
    )
    def sums(readings):
        return readings.group_by("k").aggregate(total=readings.x.sum())

    try:
        _exact = _Sink(str(lake / "sums_exact"), reproducible=sv.equivalent())
        _readings.pipe(sums).write(_exact).refresh(engine="polars", route="auto")
    except RouteError as _e:
        _refusal = f"`{type(_e).__name__}`: {str(_e)[:230]}..."
    else:
        raise AssertionError("exact bits should be refused on Polars")
    _tolerant = _readings.pipe(sums).write(
        _Sink(str(lake / "sums"), reproducible=sv.equivalent(floats=sv.within(abs=1e-6)))
    )
    _out = _tolerant.refresh(engine="polars", route="auto")
    mo.vstack(
        [
            mo.md(f"Exact bits: {_refusal}"),
            mo.md(f"Within 1e-6, `refresh()` reports:\n\n```text\n{_out}\n```"),
        ]
    )
    return (sums,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The refusal names the tolerance that would do. The
    [examples](https://github.com/AlexanderNenninger/sverify/blob/main/docs/examples.md) show both, step by step.
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ### SQL for DuckDB, Snowflake and Spark

    When the data lives in a warehouse, the plan goes to the warehouse.
    `report.to_sql(dialect)` writes the plan the report checked as SQL. The
    SQL computes the plan the proof covers and keeps the checks written into
    the query, such as integers at their declared width. It does not repeat
    what `run` checks on the data first: the preconditions, which it leaves
    without a comment, and the margin of a `HAVING` on a sum or average of
    doubles, which comes as a comment at its start. Both checks are yours. In
    that SQL:

    * columns are positional (`c0`, `c1`, …);
    * filters keep only TRUE rows (`IS TRUE`);
    * integers are checked at their declared width;
    * every `ORDER BY` says where NULLs go.

    Each engine's differences go through a `Dialect`:
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    import importlib.util

    # Snowflake's writer is a package of its own: offer it where it is installed.
    _dialects = ["duckdb", "spark"] + (
        ["snowflake"] if importlib.util.find_spec("sverify_snowflake") else []
    )
    dialect = mo.ui.radio(_dialects, value="duckdb", label="dialect", inline=True)
    sql_query = mo.ui.text_area(
        value="select k, qty * 2 as doubled from t where qty between 0 and 1000",
        label="query over t(k, qty, v)",
        full_width=True,
        rows=2,
    )
    mo.vstack([sql_query, dialect])
    return dialect, sql_query


@app.cell(hide_code=True)
def _(con, dialect, mo, sql_query, sv):
    import sqlglot
    from sverify.engines import UnsupportedError

    try:
        _sql = sv.verify(sql_query.value, tables={"t": con.table("t")}).to_sql(dialect.value)
        _pretty = sqlglot.transpile(_sql, read=dialect.value, pretty=True)[0]
        _out = mo.md(f"```sql\n{_pretty}\n```")
    except UnsupportedError as _e:
        _out = mo.callout(mo.md(f"`UnsupportedError` in {dialect.value}: {_e}"), kind="warn")
    except Exception as _e:
        _out = mo.callout(mo.md(f"`{_e}`"), kind="danger")
    _out
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    A query `verify` does not prove is refused with what it needs, such as
    `qty * 2` without the bound on `qty`. `node.to_sql(dialect)` writes a
    node's plan the same way.

    On Snowflake, integers are `NUMBER(38,0)` checked against the 64-bit
    range, and timestamps are `TIMESTAMP_NTZ(6)`. Every identifier is
    quoted. Interval-valued result columns are refused, because Snowflake
    has no interval type.

    For Spark and Databricks, the `"spark"` dialect targets Spark 4. It is
    also what `node.refresh(engine="spark")` runs. The dialect assumes the
    session settings of `sverify_spark.dialect.SPARK_CONF`, above all
    `spark.sql.ansi.enabled`. Without ANSI mode an overflow wraps around
    and a bad cast gives NULL. Spark answers several questions its own way,
    and the SQL spells out or refuses each:

    * `/` of integers is a double, so division is `div`. `/` of doubles
      raises on a zero divisor, as the portable semantics does, and so does
      a plan that asks for IEEE division: it gets no ±inf or NaN there.
    * `CAST(9.3e18 AS BIGINT)` raises under ANSI and saturates without it,
      and the cast admits 2⁶³ itself. `FLOOR` and `CEIL` return integers.
      Each is range-checked or repaired.
    * `SUM` of `BIGINT` raises on an overflowing partial sum even when the
      total fits, so the SQL adds in `DECIMAL(38,0)`.
    * `TIMESTAMP` is in the session time zone, and so is what `date_trunc`
      returns. The SQL stays in `TIMESTAMP_NTZ`.
    * `POWER` of doubles is Java's `StrictMath.pow`, and is refused. It rounds
      differently from the model's `pow`, and `power(±1, ±inf)` is NaN where
      C's gives 1.

    Spark runs locally, unlike Snowflake. The tests run every coverage case
    and every query of the Snowflake suite on a local Spark session
    (Java 17 or 21) and compare them with `Rel.eval`. The Lean evaluator is
    the specification. The suite runs every fixture and every update plan
    on Polars and DuckDB with random tables. It compares the results with
    each other and with `Rel.eval`, row for row in Lean's order where order
    matters. The Snowflake SQL is parsed and run on fakesnow. The
    [engine profiles](https://github.com/AlexanderNenninger/sverify/blob/main/docs/engine-profiles.md)
    list where each engine departs from the portable semantics.

    ## Doubles, time and text

    Say one of your sensors sends NaN, or a timestamp lands at the edge of
    the calendar. Floating-point measurements, timestamps and strings each
    have traps. The Lean model pins them down bit for bit where it matters,
    because a proof about the wrong semantics proves nothing.

    ### Doubles: NaN, infinities and one zero

    In IEEE 754 comparisons and in Python, NaN equals nothing, itself
    included. SQL engines (PostgreSQL, DuckDB, Spark, Snowflake) order
    doubles differently, and so does sverify's portable profile:

    > −∞ < … < 0.0 < … < +∞ < NaN

    There is one NaN, equal to itself and larger than every number. There
    is one zero: −0.0 equals 0.0, so `-0.0 >= 0` holds, and a result may
    show either. Lean's core keeps both zeros and signed NaNs, and the portable semantics
    profile reads them this way
    ([terminology](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#terminology)).
    An order like Rust's `f64::total_cmp` splits both
    ([`docs/how-it-works.md`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/how-it-works.md#doubles-under-the-portable-profile)).
    Here is a table with both zeros and NaN:
    """)
    return


@app.cell
def _(con, ibis, math):
    con.create(
        "m",
        ibis.schema({"v": "float64"}),
        [(1.5,), (math.nan,), (-1.0,), (0.0,), (-0.0,), (math.inf,), (-9999.0,), (None,)],
    )
    return


@app.cell(hide_code=True)
def _(con, display, sv):
    display.arrow(
        sv.verify(
            "select v, v > 0 as positive, v = 'NaN'::double as equals_nan,"
            " v < 'Infinity'::double as below_inf from m order by v",
            tables={"m": con.table("m")},
        ).run(con, "duckdb"),
        title="the table's doubles, as the model has them",
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The order has two consequences. First, `v > 0` keeps NaN rows, so a
    filter meant as "positive readings" lets glitches through. Only an
    upper bound (`v < 1e9`, say) removes NaN. Second, the table was given
    both zeros, which compare equal. `DISTINCT` keeps a single zero on
    every engine, and which of the two a result shows is the engine's
    choice.

    Lean models doubles exactly, as integer codes in the same order, so the
    proofs know all of this. Build a filter and see whether "no NaN"
    follows:
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    lower = mo.ui.switch(value=True, label="keep v > 0")
    upper = mo.ui.switch(value=False, label="keep v < 1e9")
    no_sentinel = mo.ui.switch(value=False, label="drop the error code v = -9999")
    mo.hstack([lower, upper, no_sentinel], justify="start", gap=2)
    return lower, no_sentinel, upper


@app.cell(hide_code=True)
def _(con, display, lower, mo, no_sentinel, sv, upper):
    from ibis import _

    _m = con.table("m")
    _conds = [
        c
        for c, on in [
            (_m.v > 0, lower.value),
            (_m.v < 1e9, upper.value),
            (_m.v != -9999.0, no_sentinel.value),
        ]
        if on
    ]
    _filtered = _m.filter(*_conds) if _conds else _m
    _report = sv.verify(
        _filtered.select("v"), ensures=[~_.v.isnan(), _.v != -9999.0, _.v.notnull()]
    )
    display.side_by_side(
        mo.md(_report._repr_markdown_()), display.arrow(_filtered, title="kept rows")
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    Comparisons with constants are exact. That includes sentinels like
    `-9999.0` and the boundary between `v > 0.5` and `v >= 0.5`.
    Arithmetic on doubles (`v * 2.5`) rounds. The checker bounds `+`, `-`,
    `*` and `/` from their inputs' bounds, with a proved rounding error
    ([float bounds](https://github.com/AlexanderNenninger/sverify/blob/main/docs/float-bounds.md#one-operations-bounds-and-overflow)).

    The portable semantics raises where an operation on finite doubles overflows to
    ±∞. Where no bound keeps `v * 2.5` finite, the report assumes it stays
    finite, and the run checks it on the data first. A ±∞ in a result
    therefore came from the data. For the same reason, `power(-inf, 0.5)`
    and a `MEDIAN` between −∞ and +∞ raise, where engines disagree.

    `FLOOR`, `CEIL`, `ROUND` and the cast to an integer are exact and
    monotone, so a bounded double rounds to a bounded integer:
    """)
    return


@app.cell
def _(con, sv):
    from ibis import _

    _m = con.table("m")
    sv.verify(
        _m.filter(_m.v.between(0, 1)).select("v", scaled=_m.v * 2.5, rounded=_m.v.round()),
        ensures=[~_.v.isnan(), _.scaled >= 0, _.rounded >= 0, _.rounded <= 1],
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ### Averages round

    A sum or average of doubles rounds, and each engine adds in its own
    order. Say every reading is at most 60. The portable semantics rounds the exact
    average once, so its average is at most 60 too, and the claim is
    proved. An engine's average can land a few units of 10⁻⁹ above it. With
    a row cap, Lean bounds how far (`StdModel.epsilon_avg_cr`). The route
    to an engine then says how close the claim comes:
    """)
    return


@app.cell
def _(ibis, sv):
    from ibis import _
    from sverify import routes as _routes

    _readings = ibis.table({"sensor": "int64", "temp": "float64"}, name="readings")
    _avg = _readings.group_by("sensor").aggregate(avg_temp=_readings.temp.mean())
    _requires = {"readings": [_.temp >= -50.0, _.temp <= 60.0, sv.max_rows(1_000_000)]}
    exact_claim = sv.verify(_avg, requires=_requires, ensures=[_.avg_temp <= 60.0])
    approx_claim = sv.verify(_avg, requires=_requires, ensures=[sv.approx(_.avg_temp <= 60.0)])
    assert (
        exact_claim.verdict == sv.Verdict.PROVED
        and not exact_claim.ensures[0].robust
        and approx_claim.verdict == sv.Verdict.PROVED
    )
    print(_routes.choose(exact_claim, "duckdb"))
    return (approx_claim,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The hint names the exit, `sv.approx`, which states the claim up to that
    rounding. With `sv.approx` the claim is proved. The report's `lenses:`
    line says which results count as the same: the doubles within the
    plan's bound (`floats="plan"`, as when `ensures` names no observation):
    """)
    return


@app.cell
def _(approx_claim):
    print(approx_claim.lenses)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    Without the row cap, the sum has no bound at all. With the number of
    rows open, Lean cannot say how far an engine's sum is from the
    portable profile's. A claim that reads only the sign of the total still goes
    through, since adding values of one sign keeps the sign in every
    order. A tolerance you state has nothing to meet it with. The route
    refuses it and names the exits, a row cap or `floats="plan"`:
    """)
    return


@app.cell
def _(ibis, sv):
    from ibis import _
    from sverify.routes import choose as _choose

    _readings = ibis.table({"sensor": "int64", "temp": "float64"}, name="readings")
    _sums = _readings.group_by("sensor").aggregate(total=_readings.temp.sum())
    _requires = {"readings": [_.temp >= 0.0, _.temp <= 60.0]}
    sign_claim = sv.verify(_sums, requires=_requires, ensures=[_.total >= 0.0])
    tolerant = sv.verify(
        _sums,
        requires=_requires,
        ensures=[_.total >= 0.0, sv.equivalent(floats=sv.within(rel=1e-6))],
    )
    assert sign_claim.verdict == sv.Verdict.PROVED and tolerant.verdict != sv.Verdict.PROVED
    print(_choose(sign_claim, "duckdb").why)
    print(_choose(tolerant, "duckdb").why)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    With `sv.max_rows(1_000_000)` in `requires`, the sum has a bound
    (`abs=0.0067, rel=2.3e-10`). A claim about the value of the total, such
    as `total <= 6e7`, is now refused with the exit `sv.approx`, as the
    average above was. The portable profile's total may sit at the limit where an
    engine's lands a hair beyond it.
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ### Timestamps and intervals

    In the model, timestamps are microseconds since 1970 (UTC), and
    intervals are durations. Comparisons with literals, `ts + interval`,
    `ts1 - ts0` and joins on time are tracked like integers. The calendar
    functions are computed exactly on the Gregorian calendar
    ([`Time.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/core/Sverify/Core/Time.lean)).
    Lean proves that `year` and the truncations grow with the timestamp,
    so a range of timestamps gives a range of years and of truncated
    months. Pick a time window and
    see what Lean derives:
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    start = mo.ui.date(value="2024-03-01", label="from")
    end = mo.ui.date(value="2024-04-01", label="until (exclusive)")
    mo.hstack([start, end], justify="start", gap=2)
    return end, start


@app.cell
def _(display, dt, end, ibis, mo, start, sv):
    events = ibis.table({"ts": "timestamp"}, name="events")
    _lo = dt.datetime.combine(start.value, dt.time())
    _hi = dt.datetime.combine(end.value, dt.time())
    _in_window = events.filter(events.ts >= _lo, events.ts < _hi)
    _report = sv.verify(
        _in_window.select(
            "ts",
            year=_in_window.ts.year(),
            hour=_in_window.ts.hour(),
            month_start=_in_window.ts.truncate("M"),
            week_start=_in_window.ts.truncate("W"),
            a_minute_later=_in_window.ts + ibis.interval(minutes=1),
        )
    )
    display.table(
        [(c, str(f)) for c, f in _report.facts.items()], ["column", "what Lean knows"]
    ) if _lo < _hi else mo.md("*Pick an end after the start.*")
    return (events,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    Within one calendar year, `year` is that exact integer. Truncations
    stay inside the window's range, rounded down. `hour` is in `[0, 23]`, a
    proved range that doesn't grow with the timestamp. Without the filter,
    truncating the column to a month still proves with no bound, since the
    column's type holds `ts` to the years 0001 to 9999. A computed
    timestamp such as `ts + 1 day` can leave that range, and truncating it
    may fail near the end; sverify then asks you to declare a bound
    (chapter 4 shows how inferred bounds work). Truncating the column as
    read:
    """)
    return


@app.cell
def _(events, sv):
    sv.verify(events.select(month_start=events.ts.truncate("M")))
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ### Decimals, and the types sverify reads

    Money is a decimal, and a scale that drops a cent is a wrong answer that
    looks right. Sverify reads each column's type and keeps a decimal's
    precision and scale through the plan: a price of `DECIMAL(10, 2)` times
    a quantity is still in cents. A type sverify doesn't model yet is
    refused when sverify reads the table, with the cast that gets you
    through. Load order lines whose ids came in as unsigned integers:
    """)
    return


@app.cell
def _(pa, sv):
    import decimal as _decimal

    _raw = pa.table(
        {
            "id": pa.array([1, 2], pa.uint32()),
            "price": pa.array(
                [_decimal.Decimal("9.99"), _decimal.Decimal("0.10")], pa.decimal128(10, 2)
            ),
            "qty": pa.array([3, 7], pa.int64()),
        }
    )
    con_lines = sv.connect()
    con_lines.put("lines", _raw)
    _lines = con_lines.table("lines")
    try:
        sv.verify(_lines.select("id", total=_lines.price * _lines.qty))
    except sv.errors.UnsupportedError as _e:
        print(f"UnsupportedError: {_e}")
    con_lines.put("lines", _raw.set_column(0, "id", _raw["id"].cast(pa.int64())))
    return (con_lines,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    With the ids cast to a signed integer before sverify reads the table,
    the plan is proved, and the total keeps the price's scale
    (`Rel.kinds_sound`):
    """)
    return


@app.cell
def _(con_lines, sv):
    _lines = con_lines.table("lines")
    _totals = sv.verify(_lines.select("id", total=_lines.price * _lines.qty))
    assert _totals.verdict == sv.Verdict.PROVED
    {"total": str(_totals.output["total"]), "rows": _totals.run(con_lines, "duckdb").to_pylist()}
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ### Text

    In the model, strings are sequences of Unicode characters. `substring`,
    `strpos`, `character_length`, `trim`, `||` and `LIKE` are computed
    exactly. The test suite checks them against DuckDB on random strings. Here is the checked plan on DuckDB and on Polars, on some
    awkward words:
    """)
    return


@app.cell
def _(con, display, ibis, sv):
    con.create("w", ibis.schema({"word": "string"}), [("Grüße",), ("naïve ",), ("a%b",), (None,)])
    _w = con.table("w")
    _words = _w.select(
        "word",
        middle=_w.word.substr(1, 3),
        len=_w.word.length(),
        literal_percent=_w.word.like("a\\%b"),
        trimmed=_w.word.strip(),
        eszett=_w.word.find("ß"),
    )
    _report = sv.verify(_words)
    display.side_by_side(
        *(
            display.arrow(_report.run(con, _engine), title=_engine)
            for _engine in ("duckdb", "polars")
        )
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    `UPPER`, `LOWER` and regular expressions are black boxes. Lean knows
    they return a string (or a boolean). No proof depends on which one,
    because Unicode case mapping and regex engines are large and
    engine-specific. A regular expression is a possible runtime error
    unless Lean can see that it compiles. Patterns in a conservative subset
    of Rust's syntax are accepted, and anything fancier is reported. Rust's
    `regex` crate doesn't support a back-reference like `\1` at all:
    """)
    return


@app.cell
def _(con, sv):
    from ibis import _

    _w = con.table("w")
    sv.verify(
        _w.filter(_w.word.notnull()).select(
            n=_w.word.length(),
            shout=_w.word.upper().concat("!"),
            has_digits=_w.word.re_search("[0-9]+"),
            repeated=_w.word.re_search(r"(a|b)\1"),
        ),
        ensures=[_.n >= 0, _.shout.notnull()],
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    Contracts don't track string contents yet: `startswith('acc')` in a
    filter doesn't let Lean prove `startswith('ac')` afterwards. Lengths,
    NULLs and errors are tracked.

    You can now keep a join up to date from its changes. You can stack
    contracted transforms into layers that pass only their changes along,
    and rely on their guarantees in every state while only each batch is
    checked. You can refresh a node on DuckDB, Polars or Spark, hand a plan
    to Snowflake as SQL, and tell where an engine could depart from the
    model. The next chapter, [Running it in production](?file=06_running_in_production.py),
    covers the work around a proved pipeline: checking its file in CI,
    testing it, its credentials, its lineage and a bound on its state.
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ← 4. [Contracts](?file=04_contracts.py) · 6. [Running it in production](?file=06_running_in_production.py) →
    """)
    return


if __name__ == "__main__":
    app.run()
