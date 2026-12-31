# Bad rows: quarantine and hold

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>

The examples on this page run in order (`python/tests/test_readme.py`), from this setup:

``` python
import ibis
import pyarrow as pa
import sverify as sv
from ibis import _
from sverify.io import Changes, StaticSource

orders = StaticSource(
    pa.table({"id": [1, 2], "customer": ["ada", "bob"], "amount": [30, 5]}), name="orders"
)
orders.apply(Changes(inserts=[(3, "cy", 50)], deletes=[(1, "ada", 30)]))  # now orders holds bob and cy
from sverify.io import DeltaSink, DeltaSource
```

A batch that breaks a precondition on a source raises [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError) by default, and the refresh commits nothing. To choose otherwise, set [on_violation](../reference/ContractedTransform.md#sverify.ContractedTransform.on_violation) on the transform or on the source:

- `"quarantine"` sets the rows that break a precondition aside, with the reason, and the node runs on the others.
- `"hold"` commits nothing for the batch and holds the node at its versions. The next refresh reads the batch again, so a fix upstream lets it through. If the sink's write failed at the refresh before, a held refresh writes that earlier batch.
- `"error"` is the default.

A run-time check of the plan that fires on a batch holds the node the same way, whatever the setting. A product that overflows to infinity is one such check. Nothing is committed, and [Refresh.alert()](../reference/types.Refresh.md#sverify.types.Refresh.alert) names the check, with no rows. To remove the check, state the bound it needs in `requires=`.

The run stopped part-way, so sverify drops the node's in-memory state. At its next refresh, a node with a sink resumes from the sink, and a node without one starts from scratch.

The transform's setting holds over the source's. Where two transforms fused into one node state the same condition, the stricter setting holds: error, then hold, then quarantine.

``` python
from deltalake import write_deltalake

write_deltalake(
    "lake/raw_orders",
    pa.table({"id": [1, 2, 3, 3], "customer": ["ada", "bob", "cy", "dee"], "amount": [30, -5, 7, 8]}),
)


@sv.transform(
    requires={"orders": [_.amount >= 0, sv.unique("id")]},
    ensures=[_.amount >= 0, sv.unique("id")],
    on_violation="quarantine",
)
def clean(orders):
    return orders.select("id", "customer", "amount")


raw = DeltaSource("lake/raw_orders", name="orders")
node = raw.pipe(clean).write(DeltaSink("lake/clean"))
r = node.refresh()
print(r)
# clean:
#   computed
# ...
#   quarantine: orders: 3 row(s) quarantined (1 × (_.amount >= 0), 2 × unique(id)), 3 in quarantine at lake/clean_quarantine
# ...
r.outcome           # "quarantined"
node.quarantined()  # the rows set aside, with _conditions, _reason, _source_version
```


# Which rows are set aside

The rows set aside depend on the source's rows alone, so a refresh batch by batch and a recompute agree, except in a [final time bucket](#final-time-buckets):

- A row on which a row condition is FALSE or NULL (ranges, NOT NULL, value sets, inferred bounds).
- Among the other rows, every row of a key that occurs on more than one distinct row (`sv.unique`, `sv.key`). Both rows of a repeated `id` with different values go, the one the node held before included. Rows identical in every column count once: a redelivered duplicate of a kept row is set aside beside it, and the kept row stays. The rule needs no order between rows, so it gives the same answer under every profile ([tie order](../semantics/portable-semantics.md#tie-order-and-determinism)).
- [max_rows](../reference/max_rows.md#sverify.max_rows), [arrives_within](../reference/arrives_within.md#sverify.arrives_within) and the other conditions on a table as a whole have no rule for which rows break them. A batch that breaks one holds the node, as `"hold"` does, and the report says why. After a restart, they are checked on the rows that the source still returns ([purged sources](how-to-custom-io.md#sources-whose-old-rows-are-purged)).

Every precondition holds on the rows kept, so the node's contract holds on what it reads. A Lean theorem proves this for the rule, on the snapshot with identical rows collapsed (see [the proved theorems](../design/proved-theorems.md)). The batch checks then run on the kept rows as on any batch, and a row the rule let through by mistake would raise. [`tests/test_quarantine.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_quarantine.py) compares every refresh of random batches with the rule.

A fix upstream releases rows. A delete or an update of a row set aside takes the row out of the quarantine, and the updated row is judged again. A key that is on one row again lets that row through. The report counts what each refresh set aside, released and saw deleted upstream.


## Final time buckets

A node with [arrives_within](../reference/arrives_within.md#sverify.arrives_within) never changes a [final bucket](how-to-time-buckets.md), also where quarantine moves one of its rows:

- If a second copy of an `id` arrives after the first one's bucket is final, both rows are set aside, and the bucket still counts the first. The report lists it as already published and kept (`retracted_final`).
- If you then delete one copy upstream, the other is released. If its bucket is final, the bucket stays as it is, whether or not it counts the row (`released_final`). That includes a row that arrived late: quarantine set it aside before its time was checked, so it doesn't hold the node.

In both cases a recomputation over a complete source gives the other answer: it leaves out a row that is set aside, and counts one that was released. So the bucket in the sink changes that way if you change the query or a condition, since the node is then computed again.


# Storing set-aside rows

A stored node writes the rows it sets aside to a table next to its sink, where the sink has one by default: a Delta table by path or an Iceberg table. A Unity Catalog table and a sink of your own have none, and keep the rows in memory unless [write](../reference/Node.write.md#sverify.Node.write) names a [quarantine](../reference/types.StageRefresh.md#sverify.types.StageRefresh.quarantine). The table's name is the sink's URI, or Iceberg identifier, with `_quarantine` appended. `.write(sink, quarantine=DeltaSink(...))` names another table, and `quarantine=False` keeps the rows in memory.

Each write replaces the table's rows, so sverify only writes to a table of its own, which it knows by the record of an earlier write. If something else holds that name, the refresh raises `ValueError` and writes nothing. Name another table, or move that one away. Two nodes can't share one quarantine table.

The table has one row per distinct row set aside. Each row holds the source, the row as JSON, its copies, the conditions it breaks, the reason, the source version that set it aside, when, and the node. Each write records the node's epoch and source versions. Sverify writes the table before the node's sink, so the table never lags the data it explains. A row that passes again leaves the table after the sink's write; if a job stops in between, the row is in both, with no conditions here, until the next refresh. The table's format is stable within 1.x ([1.x stability](../semantics/stability.md)).

If the source may purge rows, a row can have up to three more rows in the table between those two writes, so sum [copies](../reference/engines.parts.Backend.md#sverify.engines.parts.Backend.copies) if you count them:

- Copies that this refresh set aside, beside ones that were there already, with the later source version.
- Copies that pass now.
- Copies that the source deleted, with a reason that says so.

A job that restarts there tells by them what the sink has, and what this refresh had read. Once the sink is written, the table has one row for each again.

The table may have the only copy of a row, if its source no longer returns it: a query over a table that is purged, or a folder whose old files are removed. A restarted job keeps such a row in quarantine, as a running job does. If you change the rules, it's judged by the new ones like any other row, and goes to the node if it passes. To remove a row for good, delete it from the quarantine table while the job isn't running. That also holds for a row that the source still returns and that passes now: a restarted job doesn't look for it.

One case needs that. A job stops between its two writes, and a source of your own deletes a row that this refresh had just read, before the restart. If the source's next batch doesn't mention the row, the job can't tell it from a purged one. It keeps the row, and the refresh says how many it kept. If that refresh stops too, the next one doesn't say it again.

If the source did delete the row, stop the job first, because a running job writes the row back. Then remove it, and start the job again:

- If the row is in the sink, delete it there. If the node aggregates, delete the row of its group, and the restarted job computes the group again. Or write the node to a new sink, if the source still has all its rows.
- If it's in quarantine, delete its entry, and no other. A row that clashed with it stays in quarantine. To move that one to the node, have the source delete it in one refresh and add it again in the next.

After a restart, a new row can have the [key of a stored row](how-to-custom-io.md#sources-whose-old-rows-are-purged) that the source no longer returns. The new row is then set aside alone, and the stored one stays. If a job stopped between its two writes, the quarantine table can list the stored row too, although the sink still has it. The new row's entry has the same key, so compare all the columns that the sink has. Delete the entry that equals the stored row while the job isn't running, and keep the other: it may be the only copy of the new row. If you can't tell them apart, leave both. The extra entry does no harm.


# Reading outcomes and alerts

[Refresh.outcome](../reference/types.Refresh.md#sverify.types.Refresh.outcome) gives a job its exit code. It is `"ok"`, `"quarantined"` (rows are set aside) or `"held"` (a node skipped a batch).

[Refresh.alert()](../reference/types.Refresh.md#sverify.types.Refresh.alert) gives a short Markdown text for whoever is on call: what broke, how many rows, where they are, and what to do. [Refresh.to_json()](../reference/types.Refresh.md#sverify.types.Refresh.to_json) gives the whole refresh as JSON ([`refresh.schema.json`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/schemas/refresh.schema.json)). Both leave the rows themselves out, since they go to CI artifacts and issues that more people read than read the data. To see rows:

- `alert(rows=True)` shows five as a table.
- `to_json(examples=True)` writes up to ten per source in `examples`.
- `PreconditionError.rows` and `QuarantineReport.examples` hold them in the process.


# Handling schema changes

A change to the schema that a contract cannot follow raises [SchemaError](../reference/errors.SchemaError.md#sverify.errors.SchemaError), and its message names the column, the version and the contract:

``` text
`orders.id` became nullable at v12, and the new rows have NULLs in it; `paid`
requires _.id.notnull(). Fix the upstream, or handle NULLs in `paid` (e.g.
`.fill_null(0)`) and relax `requires`.
```
