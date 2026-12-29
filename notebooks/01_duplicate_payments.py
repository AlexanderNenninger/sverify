# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "deltalake",
#     "ibis-framework[duckdb]==12.0.0",
#     "marimo",
#     "pyarrow==27.0.0",
#     "sverify[duckdb,polars,delta,spark]==0.13.0",
# ]
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(width="compact", app_title="1. Duplicate card payments")


@app.cell(hide_code=True)
def _():
    import marimo as mo
    from sverify import display

    return display, mo


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    [README](https://github.com/AlexanderNenninger/sverify#the-tour) · 2. [Sensor alerts](?file=02_sensor_alerts.py) →
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    # 1. Duplicate card payments, from a Delta table

    Say you're on the payments team. A customer was charged twice for the
    same coffee, and by the time support hears about it, they've already
    tweeted. You want to catch these double charges, the same card paying
    the same amount at the same merchant twice within five minutes, and
    refund them first.

    The rule comes from the [query catalogue](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/catalogue/INDEX.md)
    (`fin-duplicate-payments`). Stream processors write it as an interval
    join. Here it is a self-join on a Delta Lake table of card transactions.
    The refund queue relies on what you hand it: no charge matched with
    itself, each pair in time order, and nothing left over when a charge is
    reversed.

    You go through the whole job:

    1. read the transactions from a Delta table, with its Change Data Feed;
    2. write the rule in Ibis and state its contract: what it assumes about
       the input and what the refund queue may rely on;
    3. have the checker prove the contract before any data runs;
    4. run the checked plan on DuckDB and Polars, and see the SQL a
       warehouse would run ([the engines](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/stability.md#engines) says what each
       engine runs and which SQL sverify writes);
    5. keep the result up to date from the change feed as new transactions
       arrive and old ones are reversed, and compare it with the usual
       "process the new rows" job;
    6. write the result to a Delta table that carries the contract, so the
       next job can build on it.
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 1. The source: a Delta table of transactions

    Amounts are integer cents. The rule compares amounts for equality, and
    a DOUBLE amount doesn't compare exactly. The table has the Change Data
    Feed on, so later runs can read what changed. A CHECK constraint says
    that amounts are not negative.

    The data has one real double charge and a near miss on card 11, half an
    hour apart. Card 12's two payments arrived without a merchant.
    """)
    return


@app.cell
def _():
    import datetime as dt
    import os
    import tempfile
    from pathlib import Path

    import ibis
    import pyarrow as pa
    import sverify as sv
    from deltalake import DeltaTable, write_deltalake
    from sverify.engines import ENGINES
    from sverify.io import DeltaSink, DeltaSource

    # DuckDB and Polars are both installed here: DuckDB runs what names no engine.
    os.environ.setdefault("SVERIFY_ENGINE", "duckdb")

    lake = Path(tempfile.mkdtemp())  # a local "lake"; any Delta URI works, with storage_options

    TXN_SCHEMA = pa.schema(
        [
            pa.field("txn_id", pa.int64(), nullable=False),
            pa.field("card_id", pa.int64(), nullable=False),
            pa.field("merchant", pa.string()),
            pa.field("amount_cents", pa.int64(), nullable=False),
            pa.field("ts", pa.timestamp("us"), nullable=False),
        ]
    )

    def at(h, m):
        return dt.datetime(2026, 3, 2, h, m)

    def txns(*rows):
        return pa.Table.from_pylist(
            [dict(zip(TXN_SCHEMA.names, r, strict=True)) for r in rows], schema=TXN_SCHEMA
        )

    first_load = txns(
        (1, 10, "coffee", 450, at(8, 0)),
        (2, 10, "coffee", 450, at(8, 2)),  # charged twice, two minutes apart
        (3, 11, "books", 2599, at(9, 0)),
        (4, 11, "books", 2599, at(9, 30)),  # same amount, but half an hour later
        (5, 12, None, 999, at(10, 0)),
        (6, 12, None, 999, at(10, 1)),  # no merchant: not a duplicate
    )
    write_deltalake(
        lake / "transactions",
        first_load,
        configuration={"delta.enableChangeDataFeed": "true"},
    )
    DeltaTable(lake / "transactions").alter.add_constraint({"non_negative": "amount_cents >= 0"})
    return (
        DeltaSink,
        DeltaSource,
        DeltaTable,
        ENGINES,
        at,
        dt,
        first_load,
        ibis,
        lake,
        sv,
        txns,
        write_deltalake,
    )


@app.cell(hide_code=True)
def _(display, first_load):
    display.arrow(first_load, title="transactions (Delta, version 0 + constraint = v1)")
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 2. The rule and its contract

    Write the rule in plain Ibis, and state its contract in a decorator.
    The rule pairs a charge with any later one on the same card, merchant
    and amount within five minutes, whichever of the two ids is smaller.
    Of two charges with the same timestamp, the smaller id comes first, so
    each pair appears once.
    The checker proves the contract before any data runs. The contract
    writes down what everyone involved counts on:

    * `requires` is what the job assumes about its input. Transaction ids
      are unique and amounts are not negative.
    * `ensures` is what the refund queue relies on. There is one row per
      pair of transactions, and no charge is its own duplicate.
      Every row has a merchant and a non-negative amount, and the duplicate
      is no earlier than the first.

    The checks in `ensures` are the ones you would write as dbt tests and
    run on yesterday's data (`unique`, `not_null`, `accepted_range`, an
    expression test). Here the checker proves them before the job runs, for
    every input that meets `requires`.
    """)
    return


@app.cell
def _(ibis, sv):
    from ibis import _

    def find_duplicates(transactions):
        a, b = transactions, transactions.view()
        return a.join(
            b,
            (a.card_id == b.card_id)
            & (a.merchant == b.merchant)
            & (a.amount_cents == b.amount_cents)
            & (a.txn_id != b.txn_id)
            & (b.ts >= a.ts)
            & ((b.ts > a.ts) | (a.txn_id < b.txn_id))
            & (b.ts <= a.ts + ibis.interval(minutes=5)),
        ).select(
            first_txn=a.txn_id,
            duplicate_txn=b.txn_id,
            card_id=a.card_id,
            merchant=a.merchant,
            amount_cents=a.amount_cents,
            first_ts=a.ts,
            duplicate_ts=b.ts,
        )

    REQUIRES = {
        "transactions": [
            sv.unique("txn_id"),
            _.amount_cents >= 0,
        ]
    }
    ENSURES = [
        sv.unique("first_txn", "duplicate_txn"),
        _.first_txn != _.duplicate_txn,
        _.merchant.notnull(),
        _.amount_cents >= 0,
        _.first_ts <= _.duplicate_ts,
    ]

    @sv.transform(requires=REQUIRES, ensures=ENSURES)
    def duplicate_payments(transactions):
        return find_duplicates(transactions)

    return ENSURES, REQUIRES, duplicate_payments, find_duplicates


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    Next, build it. The Delta table is a source, and piping the source into
    the rule builds a node. Building the node proves the contract, and a
    `VerificationError` would stop here. The node's first refresh loads the
    current snapshot:
    """)
    return


@app.cell
def _(DeltaSource, duplicate_payments, lake, sv):
    transactions = DeltaSource(str(lake / "transactions"))
    dups = transactions.pipe(duplicate_payments)
    report = duplicate_payments.report
    assert report.verdict == sv.Verdict.PROVED and not report.issues
    first_refresh = dups.refresh()
    return dups, first_refresh, report, transactions


@app.cell(hide_code=True)
def _(mo, report):
    mo.md(report._repr_markdown_())
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    Every postcondition is proved, and no runtime error is possible. Each
    one follows from the plan:

    * `unique(first_txn, duplicate_txn)`: `txn_id` is a key of the input, so
      a pair of ids identifies a pair of rows.
    * `merchant` is never NULL, although the column is nullable. Rows join
      only when `a.merchant = b.merchant` is TRUE. `NULL = NULL` is not
      TRUE, so card 12's payments never match. pandas' `merge` matches NaN
      with NaN, and so does a Polars join with `nulls_equal=True`. Porting
      this rule to a dataframe library can change its result.
    * `first_ts <= duplicate_ts` comes from the join condition, which holds
      on every output row.

    The first refresh reports where each precondition came from:
    """)
    return


@app.cell
def _(dups, first_refresh):
    [str(p) for p in first_refresh[dups.name].preconditions]
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The amount bound comes from the table's Delta CHECK constraint. The key
    is checked on the data, since Delta doesn't enforce keys. A later batch
    checks only the files it added.

    The node holds the one double charge in the data. The near miss and
    card 12's pair without a merchant are left out:
    """)
    return


@app.cell(hide_code=True)
def _(display, dups):
    display.arrow(dups.to_arrow(), title="duplicate_payments")
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ### Break the rule

    A common bug in a self-join is a row matching itself, which refunds
    every payment as its own duplicate. Drop the two conditions on
    `txn_id`, and the checker re-checks the contract:
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    order = mo.ui.radio(
        {"compare the ids": "ids", "no condition": "none"},
        value="compare the ids",
        label="pair condition",
        inline=True,
    )
    order
    return (order,)


@app.cell(hide_code=True)
def _(ENSURES, REQUIRES, ibis, mo, order, sv):
    _t = ibis.table(
        {
            "txn_id": "!int64",
            "card_id": "!int64",
            "merchant": "string",
            "amount_cents": "!int64",
            "ts": "!timestamp",
        },
        name="transactions",
    )
    _a, _b = _t, _t.view()
    _pair = {
        "ids": (_a.txn_id != _b.txn_id) & ((_b.ts > _a.ts) | (_a.txn_id < _b.txn_id)),
        "none": ibis.literal(True),
    }[order.value]
    _expr = _a.join(
        _b,
        (_a.card_id == _b.card_id)
        & (_a.merchant == _b.merchant)
        & (_a.amount_cents == _b.amount_cents)
        & _pair
        & (_b.ts >= _a.ts)
        & (_b.ts <= _a.ts + ibis.interval(minutes=5)),
    ).select(
        first_txn=_a.txn_id,
        duplicate_txn=_b.txn_id,
        card_id=_a.card_id,
        merchant=_a.merchant,
        amount_cents=_a.amount_cents,
        first_ts=_a.ts,
        duplicate_ts=_b.ts,
    )
    mo.md(sv.verify(_expr, requires=REQUIRES, ensures=ENSURES)._repr_markdown_())
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    Without them, every transaction is its own duplicate, and
    `first_txn != duplicate_txn` is refused because it is false. The checker
    catches this without running anything and without test data that
    contains the bad case.

    A postcondition can also fail because a fact about the input is
    missing. Without `_.amount_cents >= 0` in the requires, nothing says an
    amount is never negative. The report names the precondition that would
    prove `amount_cents >= 0`:
    """)
    return


@app.cell
def _(ENSURES, find_duplicates, ibis, mo, sv):
    _transactions = ibis.table(
        {
            "txn_id": "!int64",
            "card_id": "!int64",
            "merchant": "string",
            "amount_cents": "!int64",
            "ts": "!timestamp",
        },
        name="transactions",
    )
    _without_bound = {"transactions": [sv.unique("txn_id")]}
    mo.md(
        sv.verify(
            find_duplicates(_transactions), requires=_without_bound, ensures=ENSURES
        )._repr_markdown_()
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The checker only suggests the precondition. The contract stays
    unproved until you declare the bound in `requires`. Then each run
    checks the bound on the data.
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 3. New transactions: keeping the result up to date

    An hour later, two things have happened to the source table:

    * Transaction 7 arrived late. Card 11 paid 25.99 for books at 09:03, a
      duplicate of transaction 3, which was loaded in the first run.
    * Transaction 2 was reversed and deleted, so the coffee pair is no
      longer a double charge.
    """)
    return


@app.cell
def _(DeltaTable, at, lake, txns, write_deltalake):
    _dt = DeltaTable(lake / "transactions")
    late = txns((7, 11, "books", 2599, at(9, 3)))
    write_deltalake(_dt, late, mode="append")
    _dt.delete("txn_id = 2")
    return (late,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ### The usual incremental job

    The common way to avoid recomputing the self-join is a watermark: find
    the duplicates among the rows that arrived since the last run, and
    append them to the output. The watermark job is fast and gets both
    changes wrong:
    """)
    return


@app.cell
def _(find_duplicates, ibis, late):
    naive_new = find_duplicates(ibis.memtable(late)).to_pyarrow().to_pylist()
    naive = [(1, 2)] + [(r["first_txn"], r["duplicate_txn"]) for r in naive_new]
    naive  # last run's (1, 2) plus whatever the new rows contain
    return (naive,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The watermark job misses (3, 7), because transaction 3 is not among
    the new rows. It keeps (1, 2), because an append-only job never sees
    the reversal. A customer is refunded for a charge that no longer
    exists.

    Fixing this by hand means joining the new rows with the old ones in
    both directions and handling deletes and updates. That is the delta
    rule of a join, `Δ(A ⋈ B) = ΔA ⋈ (B + ΔB) + A ⋈ ΔB`, and it is easy to
    get subtly wrong.

    ### The node's refresh

    `dups.refresh()` reads the Change Data Feed from the version the node
    was computed at. It checks the preconditions on the new rows only.
    Then it runs the delta plans that Lean derived and proved equal to a
    full recompute:
    """)
    return


@app.cell
def _(DeltaSource, duplicate_payments, dups, lake):
    _refresh = dups.refresh()
    _from_scratch = DeltaSource(str(lake / "transactions")).pipe(duplicate_payments)
    _from_scratch.refresh()
    assert dups.to_arrow().to_pylist() == _from_scratch.to_arrow().to_pylist()
    print(_refresh)
    return


@app.cell(hide_code=True)
def _(display, dups, mo, naive):
    _pairs = [(r["first_txn"], r["duplicate_txn"]) for r in dups.to_arrow().to_pylist()]
    assert _pairs == [(3, 7)] and sorted(naive) != _pairs
    mo.vstack(
        [
            display.arrow(dups.to_arrow(), title="duplicate_payments after the refresh"),
            mo.md(
                "The late duplicate is found and the reversed pair is gone. The node "
                "holds the same rows as a new one computed from scratch."
            ),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The report names the one thing the proof takes on trust: that the change
    feed turns the old snapshot into the new one ("Δ trusted as coming from
    Delta CDF"). Where the feed is gone (CDF off, files vacuumed), the
    refresh diffs the two snapshots and says so. `dups.refresh(audit=True)`
    also compares every batch with a recompute before applying it.

    ## 4. The sink carries the contract

    `dups.write(DeltaSink(...))` stores the node in a Delta table. Every
    refresh writes it exactly once per state. The commit is keyed by the
    source versions, so a retried job can't write a batch twice.

    The first write creates the table. The proved guarantees become NOT
    NULL columns and CHECK constraints, and the plan and contract go into
    the commit metadata. Later writes MERGE only the change.
    """)
    return


@app.cell
def _(DeltaSink, dups, lake):
    stored = dups.write(DeltaSink(str(lake / "duplicate_payments")))
    print(stored.refresh())
    print(stored.refresh())  # the same state again: already committed, nothing written
    return


@app.cell
def _(DeltaSource, lake):
    contract = DeltaSource(str(lake / "duplicate_payments")).contract()
    contract
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The refund queue's own job reads that table. The table's schema and
    constraints discharge the job's preconditions, and the contract put
    them there. Whoever maintains the job needn't re-check the data:
    """)
    return


@app.cell
def _(DeltaSource, lake, sv):
    from ibis import _

    @sv.transform(
        requires={"dups": [_.amount_cents >= 0, _.merchant.notnull()]},
        ensures=[_.refund_cents >= 0, _.merchant.notnull()],
    )
    def refunds(dups):
        return dups.select(dups.duplicate_txn, dups.merchant, refund_cents=dups.amount_cents)

    refund_queue = DeltaSource(str(lake / "duplicate_payments"), name="dups").pipe(refunds)
    [str(p) for p in refund_queue.refresh()[refund_queue.name].preconditions]
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 5. One plan, every engine

    You might develop on DuckDB on a laptop and run the job elsewhere in
    production. The node's plan is the one Lean checked. Sverify runs that
    plan on each engine through the engine's own translation. The
    translation keeps Lean's semantics or refuses the plan: NULL keys never
    match, integers don't wrap around, and ties stay open as the portable semantics
    leaves them.

    Lean's portable profile is the portable semantics, one of the
    [profiles that refine the core](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/core-semantics.md#terminology).
    [The engines](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/stability.md#engines) lists which engines run plans, each with a profile
    of its own. With `route="auto"`, `refresh` also says how the proof reaches
    the engine ([the guide](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/how-to-engines-and-sql.md#routes-classes-and-profiles)).
    A node refreshed with `engine=` has the same rows on each:
    """)
    return


@app.cell
def _(ENGINES, duplicate_payments, dups, transactions):
    on_each = {}
    for _engine in ENGINES:
        _node = transactions.pipe(duplicate_payments)
        _node.refresh(engine=_engine)
        on_each[_engine] = _node.to_arrow().to_pylist()
    assert all(rows == dups.to_arrow().to_pylist() for rows in on_each.values())
    {e: len(rows) for e, rows in on_each.items()}
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    For a warehouse, sverify writes the plan as SQL. The SQL is long because
    it spells out every choice an engine would otherwise make. The Spark
    SQL is what `engine="spark"` runs. The Snowflake SQL, with
    `sverify[snowflake]` installed, runs in your account, from the written SQL
    ([the engines](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/stability.md#engines)):
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    import importlib.util

    # Snowflake's writer comes with `sverify[snowflake]`.
    _dialects = ["spark", "duckdb"]
    if importlib.util.find_spec("sverify_snowflake"):
        _dialects.insert(0, "snowflake")
    dialect = mo.ui.radio(_dialects, value=_dialects[0], inline=True)
    dialect
    return (dialect,)


@app.cell(hide_code=True)
def _(dialect, dups, mo):
    mo.md(f"```sql\n{dups.to_sql(dialect.value)}\n```")
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## What you got

    You now have a refund queue you can rely on. The checker proved its
    guarantees before a single row ran. It would have caught a self-join
    bug at definition time. The preconditions came from Delta's schema and
    constraints where those state them, and from the data where they
    don't. The same plan gives the same rows on DuckDB and Polars. The
    result stays right as charges arrive and get reversed, where the
    watermark job got two rows wrong. The next job builds on the stored
    table without checking again.

    Next up: [Sensor alerts from an Iceberg table](?file=02_sensor_alerts.py),
    where ties and NaN get involved. [Contracts](?file=04_contracts.py) and
    [Pipelines and engines](?file=05_pipelines_and_engines.py) explain the
    features used here.
    """)
    return


if __name__ == "__main__":
    app.run()
