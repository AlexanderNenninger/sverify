## io.from_query()


A source that reads new rows by a high-water mark: `fn(since)`


Usage

``` python
io.from_query(
    fn,
    *,
    cursor_on,
    name,
    schema=None,
    credentials=None,
)
```


returns the rows whose `cursor_on` column is greater than `since` (all rows when `since` is None), and the next read starts from the greatest value it returned.

This assumes rows only arrive with a greater `cursor_on` than any read before; a late or corrected row is missed. The refresh report says so, and `refresh(audit=True)` catches it: it reads `fn(None)` up to the cursor and compares. After a restart, an audited refresh also compares the rows the sink stored with the recomputation over the buckets the node still maintains, which finds a row that arrived below the cursor while the job was down if the stored rows would differ with it. A late row that the node filters out, or one in a final bucket, is not found. A row with a NULL `cursor_on` is refused: no later read would return it. A sink records the cursor with its column, so a job restarted with another `cursor_on` reads the whole table.

If old rows are purged from the table, an aggregate, window or join over it is right after a restart only where every group or key that still changes keeps all its rows. A refresh that would replace a stored row the view no longer gives raises [SinkKept](errors.SinkKept.md#sverify.errors.SinkKept). It can't see every purge: an average of 2, 4 and 6 is that of 4 alone, and a purged row that had no match in a join left nothing in the sink.


## Parameters


`fn: Callable[[Any], Any]`  
Called with the last cursor, or None; returns the new rows (an Arrow table, a Polars or pandas DataFrame, …) or None.

`cursor_on: str`  
The column whose greatest value is the cursor.

`name: str`  
The table's name in the plans that read it.

`schema: pa.Schema | None = None`  
The table's schema, if `fn(None)` may return nothing. Default: that of the first rows.

`credentials: Credentials = None`  
The secrets [fn](sql.Dialect.md#sverify.sql.Dialect.fn) reads, by name or reference ([sverify.io.Secret](io.Secret.md#sverify.io.Secret)) or a [Storage](io.Storage.md#sverify.io.Storage), so reports list them. Read one inside [fn](sql.Dialect.md#sverify.sql.Dialect.fn) with `Secret(name).value()`. Default: none.


## Returns

The source.


## Examples

``` python
import pyarrow as pa
import pyarrow.compute as pc
import sverify as sv
from sverify.io import from_query

payments = pa.table({"id": [1, 2], "ts": [10, 20], "amount": [30, 5]})


def new_payments(since):
    if since is None:
        return payments
    return payments.filter(pc.greater(payments["ts"], since))


@sv.transform()
def big(payments):
    return payments.filter(payments.amount > 10)


node = big(from_query(new_payments, cursor_on="ts", name="payments"))
node.refresh()
```
