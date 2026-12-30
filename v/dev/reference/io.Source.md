## io.Source


A table you read yourself: subclass it and implement [read](odcs.read.md#sverify.odcs.read).


Usage

``` python
io.Source(
    name, *, schema=None, assumes=None, on_violation=None, credentials=None
)
```


`read(since)` returns what is new since the cursor of the last read (a [Batch](io.Batch.md#sverify.io.Batch)), or None if nothing is. The first read gets `since=None` and returns the whole table. Each batch that changes something is a new version of the source (1, 2, …), and a refresh hands the nodes reading it exactly the change between their version and the latest:

- `kind="append"` batches are the rows added. That rests on an assumption, such as "rows are only ever appended, in order of `ts`": state it as [assumes](types.Reading.md#sverify.types.Reading.assumes), and the refresh report repeats it. `refresh(audit=True)` reads the whole table again ([reread](io.Source.md#sverify.io.Source.reread)) and raises [AuditError](errors.AuditError.md#sverify.errors.AuditError) where the assumption broke. A restarted job's first audited refresh also compares the rows its sink stored with the nodes' recomputation on the restored table, over the buckets a node still maintains: a row that changed at or below the cursor shows there if the stored rows would differ with it. A late row that every node filters out is not found, nor is one that arrived late into a final bucket.
- `kind="snapshot"` batches are the whole table. The source diffs each against the last, so the change is exact and nothing is assumed.
- `kind="changes"` batches are rows added and removed, trusted as read.

The source keeps the whole table (all columns) as of its latest version in memory, in the Python process. It needs it for [snapshot](io.Source.md#sverify.io.Source.snapshot), to diff `kind="snapshot"` batches and to digest what a restarted job reads; the views' joins and keys read the pipeline's own copy in the engine's store. That table is state sverify holds, of the size of the input, and the 1.0 size bar of \#1329 does not cover it. It has no metadata: preconditions on it are checked on the rows. Versions count reads, and a sink records the version of each source next to its cursor. A restarted job reads the whole table again, unless the source implements [restore](io.Source.md#sverify.io.Source.restore): then it starts from the table as of the cursor its sink recorded, and the first refresh reads only what is new since (`read(cursor)`). A source that cannot restore has its sink record a digest of its contents: a restarted job whose first read has the recorded digest resumes there, and writes nothing. Otherwise its stored nodes are recomputed and written again in full, with versions above the ones their sink recorded, so the sink still writes exactly once; a sink that holds other contents at a version this process also reached is written over.


## Parameters


`name: str`  
The table's name in the plans that read it.

`schema: pa.Schema | None = None`  
The table's schema. With it, building a node proves the transform's contract without reading the source, so the first read happens at the first refresh; it is needed when the first read may return nothing. Default: the first batch's.

`assumes: str | None = None`  
What the batches rest on, such as `"rows are only appended, in order of ts"`. Default: None.

`on_violation: Literal[``"error", `<span class="st">`"quarantine"``, ``"hold"``] | None`</span>` = None`  
What a refresh does with a batch that breaks a precondition on this source, for transforms that set no [on_violation](ContractedTransform.md#sverify.ContractedTransform.on_violation) of their own: `"error"`, `"quarantine"` or `"hold"` (see [sverify.transform](transform.md#sverify.transform)). Default: None, `"error"`.

`credentials: Credentials = None`  
The credentials [read](odcs.read.md#sverify.odcs.read) uses, so reports list them: secrets by name or reference ([sverify.io.Secret](io.Secret.md#sverify.io.Secret)), or a [Storage](io.Storage.md#sverify.io.Storage), whose scope says whether the table is inside. sverify never opens anything with them. Default: none.


## Attributes


`name: str`  
The table's name in the plans that read it.

`assumes: str | None`  
What the batches rest on, or None.

`credentials: tuple[Secret | Storage, …]`  
The credentials declared, as secrets and [Storage](io.Storage.md#sverify.io.Storage)s.

`on_violation`  
What a refresh does with a batch that breaks a precondition, for transforms that set none: `"error"`, `"quarantine"`, `"hold"`, or None (`"error"`).


## Examples

A source reading new rows from a list, by an increasing id:

``` python
import pyarrow as pa
import sverify as sv
from sverify.io import Batch, Source

rows = [{"id": 1, "amount": 30}, {"id": 2, "amount": 5}]


class Orders(Source):
    def read(self, since):
        new = [r for r in rows if since is None or r["id"] > since]
        if not new:
            return None
        return Batch(table=pa.Table.from_pylist(new), cursor=new[-1]["id"])


@sv.transform()
def big_orders(orders):
    return orders.filter(orders.amount > 10)


big = big_orders(Orders("orders", assumes="ids only grow"))
big.refresh()
rows.append({"id": 3, "amount": 50})
print(big.refresh())
# big_orders:
#   orders@v1→v2: 1 insert(s), 0 delete(s); Δ trusted as rows appended
#   to orders v1→v2, assuming ids only grow; reads orders in place at v2,
#   its deletes found against the table it holds
#   view big_orders: orders@v2
```


## Attributes

| Name | Description |
|----|----|
| [credentials](#credentials) | The secrets the source reads with, by name (#778). |
| [digest](#digest) | The content digest of the table as of the latest version, for a |

------------------------------------------------------------------------


#### credentials


The secrets the source reads with, by name (#778).


`credentials: tuple[Secret | Storage, …] = declared(credentials)`


------------------------------------------------------------------------


#### digest


The content digest of the table as of the latest version, for a


`digest: str | None`


source whose cursors do not last ([restore](io.Source.md#sverify.io.Source.restore)): its versions count this process's reads, so a sink records the digest with the version and tells other contents at the same version. None where the cursor does (`_by_cursor`).


## Methods

| Name | Description |
|----|----|
| [changes()](#changes) | The change from version `since` to the latest, as a refresh reads |
| [consumed()](#consumed) | `reader` has committed [version](types.Reading.md#sverify.types.Reading.version): the log drops the batches every |
| [latest()](#latest) | Read what is new, and return the latest version. |
| [read()](#read) | What is new since the last read. |
| [reread()](#reread) | The whole table as of `cursor`, read again from scratch, for |
| [restore()](#restore) | The whole table as of `cursor`, a cursor that a sink recorded in |
| [schema()](#schema) | The table's schema: `schema=` without reading, else the first |
| [snapshot()](#snapshot) | The table as of a version: the latest read, or an earlier |

------------------------------------------------------------------------


#### changes()


The change from version `since` to the latest, as a refresh reads


Usage

``` python
changes(since, until=None)
```


it: the batches read in between.


##### Parameters


`since: int`  
The version the node's state was computed from.

`until: int | None = None`  
The latest version, or None for it.


##### Returns


`SourceBatch`  
The rows the batches added and removed, or, if they are no

longer kept, the latest table.


##### Raises


`ValueError`  
`until` is not the latest version.


------------------------------------------------------------------------


#### consumed()


`reader` has committed [version](types.Reading.md#sverify.types.Reading.version): the log drops the batches every


Usage

``` python
consumed(reader, version)
```


reader has read (`ChangeLog.consumed`). A source that a restarted job restored stays one version behind each reader: a node commits before the next one resumes, at the version its own sink recorded, and the log may not know that one yet (#5356).


------------------------------------------------------------------------


#### latest()


Read what is new, and return the latest version.


Usage

``` python
latest()
```


------------------------------------------------------------------------


#### read()


What is new since the last read.


Usage

``` python
read(since)
```


##### Parameters


`since: Any`  
The cursor of the last batch read, or None on the first read (and after a batch whose cursor is None).


##### Returns


`Batch | None`  
The new rows ([Batch](io.Batch.md#sverify.io.Batch)), or None if nothing is new.


------------------------------------------------------------------------


#### reread()


The whole table as of `cursor`, read again from scratch, for


Usage

``` python
reread(cursor)
```


`refresh(audit=True)`. Override it to read only up to `cursor`, so rows that arrive meanwhile are not reported as a mismatch.


##### Parameters


`cursor: Any`  
The cursor of the latest batch.


##### Returns


`Any`  
The rows, in any form `Batch.table` takes. Default: the table of

`read(None)`, or no rows.


------------------------------------------------------------------------


#### restore()


The whole table as of `cursor`, a cursor that a sink recorded in


Usage

``` python
restore(cursor)
```


an earlier process, so a restarted job resumes from its sinks. Override it for a source whose cursors last: a log's sequence number, a high-water mark, the files read. Then `read(cursor)` must return what is new since, and the next refresh is incremental. A sink records the cursor if it has a JSON form (see `Batch.cursor`). It stores it in clear, in the table's own metadata, where every reader of the table can read it: a cursor must not be a credential, a signed URL or a token that grants access.

The restored table is trusted to be the table the stored nodes were computed from. `refresh(audit=True)` reads the whole table again on later batches, and compares the rows a restarted job's sink stored with the recomputation ([AuditError](errors.AuditError.md#sverify.errors.AuditError)).

It may be called between two reads, too, on a shallow copy of the source, which shares its consumer or connection: a node that is at another read than the job's source catches up from the table at its own cursor, and its stored rows are compared with it. So [read](odcs.read.md#sverify.odcs.read) must start at the cursor it is given, and not where a consumer stands after its last call.


##### Parameters


`cursor: Any`  
The cursor the sink recorded, as [read](odcs.read.md#sverify.odcs.read) returned it (datetimes, dates, decimals, bytes and tuples come back as they were).


##### Returns


`Any`  
The rows, in any form `Batch.table` takes, or None if the

cursor is no longer valid (the rows it points to are gone):

then the job reads the whole table, `read(None)`, and recomputes.

`Default: Any`  
None.


------------------------------------------------------------------------


#### schema()


The table's schema: `schema=` without reading, else the first


Usage

``` python
schema()
```


batch's.


------------------------------------------------------------------------


#### snapshot()


The table as of a version: the latest read, or an earlier


Usage

``` python
snapshot(version=None)
```


version whose batches the source still keeps.


##### Parameters


`version: int | None = None`  
The version, or None for the latest.


##### Returns


`Snapshot`  
The version and the rows, with no facts.


##### Raises


`ValueError`  
The source no longer keeps [version](types.Reading.md#sverify.types.Reading.version)'s batches, or [version](types.Reading.md#sverify.types.Reading.version) is newer than the latest.
