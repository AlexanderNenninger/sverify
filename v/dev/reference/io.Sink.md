## io.Sink


Where `node.write(sink)` stores a node: subclass it and implement


Usage

``` python
io.Sink(
    name, *, app_id=None, location=None, reproducible=None, credentials=None
)
```


[write](Node.write.md#sverify.Node.write).

Every refresh passes [write](Node.write.md#sverify.Node.write) the node's new state as a [SinkChange](io.SinkChange.md#sverify.io.SinkChange): the rows added and removed since the last write, or the whole table, with the contract to record. sverify writes each state exactly once: it skips a state whose `contract.epoch` the sink has already committed ([contract](io.Sink.md#sverify.io.Sink.contract)), unless another plan (`contract.plan`) committed it, or the committed state was computed from other tables (a source with another table id, `contract.table_ids`, or at a lower version: dropped and created again): then the whole table replaces those rows. By default that record is kept in memory; override [contract](io.Sink.md#sverify.io.Sink.contract) to read it back from the sink, so a restarted job does not write a state again. The nodes reading the stored node read what this process wrote, with its exact changes, unless [source](io.Sink.md#sverify.io.Sink.source) returns a source that reads the sink. A restarted job writes its first state in full, from what its sources return then: rows that a source has purged since are then removed from the sink, and a warning says so.

When two processes refresh the same sink, [write](Node.write.md#sverify.Node.write) must fail for the one that commits second: raise [sverify.errors.ConcurrentWriteError](errors.ConcurrentWriteError.md#sverify.errors.ConcurrentWriteError) if the sink no longer holds what [contract](io.Sink.md#sverify.io.Sink.contract) returned. If the sink then holds the state this refresh was writing, the refresh reports it as already committed; otherwise the error reaches the caller, and the next refresh writes the whole table.


## Parameters


`name: str`  
The stored table's name in the plans that read it.

`app_id: str | None = None`  
Identifies the writer in what the sink records. Default: `"sverify:<name>"`.

`location: str | None = None`  
Where the table is, for reports and errors. Default: [name](io.Secret.md#sverify.io.Secret.name).

`reproducible: Lenses | None = None`  
What a rerun of a state must reproduce (`sv.equivalent(...)`): the sink commits each epoch once, so a rerun has to give the same rows up to this. Default: rows and list elements as multisets, one zero and one NaN (`zeros="canon"`), doubles within the bound the checker proves for the plan (the bound `report.lenses` prints) and other values exact (`sverify.observation.PLAN_BOUND`). A sink whose consumers need the same bits on a rerun states `sv.equivalent()`; one with a fixed tolerance states it, for example `sv.equivalent(floats=sv.within(rel=1e-12))`.

`credentials: Credentials = None`  
The credentials [write](Node.write.md#sverify.Node.write) uses, so reports list them: secrets by name or reference ([sverify.io.Secret](io.Secret.md#sverify.io.Secret)), or a [Storage](io.Storage.md#sverify.io.Storage), whose scope says whether [location](io.Stored.md#sverify.io.Stored.location) is inside. sverify never opens anything with them. Default: none.


## Attributes


`name: str`  
The stored table's name in the plans that read it.

`app_id: str`  
Identifies the writer.

`location: str`  
Where the table is.

`reproducible: Lenses`  
What a rerun must reproduce.

`credentials: tuple[Secret | Storage, …]`  
The credentials declared, as secrets and [Storage](io.Storage.md#sverify.io.Storage)s.


## Examples

A sink that writes each state as a Parquet file, and keeps the contract next to it:

``` python
import tempfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import sverify as sv
from sverify.io import Contract, Sink, StaticSource


class ParquetSink(Sink):
    def __init__(self, path):
        super().__init__(Path(path).stem, location=str(path))
        self.path = Path(path)
        self.record = self.path.with_suffix(".contract.json")

    def contract(self, version=None):
        if not self.record.exists():
            return None
        return Contract.from_json(self.record.read_text(encoding="utf-8"))

    def write(self, change):
        pq.write_table(change.table, self.path)
        self.record.write_text(change.contract.to_json(), encoding="utf-8")


@sv.transform()
def big_orders(orders):
    return orders.filter(orders.amount > 10)


orders = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")
out = Path(tempfile.mkdtemp()) / "big_orders.parquet"
big = big_orders(orders).write(ParquetSink(out))
print(big.refresh().writes[0])  # big_orders from orders@v0: overwrite, 1 row(s) ...
print(big.refresh().writes[0])  # big_orders from orders@v0: already committed
```


## Attributes

| Name | Description |
|----|----|
| [credentials](#credentials) | The credentials the sink writes with, by name (#778). |
| [keeps_retired](#keeps_retired) | Whether the sink keeps the rows a view drops from its state |
| [writes_atomically](#writes_atomically) | Whether every write commits its rows and its contract together, so |

------------------------------------------------------------------------


#### credentials


The credentials the sink writes with, by name (#778).


`credentials: tuple[Secret | Storage, …] = declared(credentials)`


------------------------------------------------------------------------


#### keeps_retired


Whether the sink keeps the rows a view drops from its state


`keeps_retired: bool = ``False`


([sverify.arrives_within](arrives_within.md#sverify.arrives_within)): it writes each change, and the whole table only when `SinkChange.replace`. A view with a sink that does not retires nothing.

A sink with no [source()](io.Sink.md#sverify.io.Sink.source) can't be read back. If its sources have expired rows of its final buckets, a restarted job that has something to write raises [SinkKept](errors.SinkKept.md#sverify.errors.SinkKept) rather than replace them. Rows that expire while the job is down are lost with that write, which warns.


------------------------------------------------------------------------


#### writes_atomically


Whether every write commits its rows and its contract together, so


`writes_atomically: bool = ``False`


the table never holds one state's rows beside another's record. A sink that sets it also promises what every sink is trusted for: nothing else writes its table. Then a restarted job resumes the stored node from the rows [source()](io.Sink.md#sverify.io.Sink.source) reads, under the record [contract()](io.Sink.md#sverify.io.Sink.contract) reads, instead of computing it again. If either promise is false, the node's state is wrong and no error says so. Default False: a restarted job computes the node again, and the sink's record only decides whether a write is skipped.


## Methods

| Name | Description |
|----|----|
| [contract()](#contract) | The contract of the last state the sink committed, so that a |
| [source()](#source) | The stored table as a versioned source, for the nodes reading the |
| [write()](#write) | Write one state of the node. |

------------------------------------------------------------------------


#### contract()


The contract of the last state the sink committed, so that a


Usage

``` python
contract(version=None)
```


state is written once. Override it to read the contract back from the sink (see the example).


##### Parameters


`version: int | None = None`  
The sink's version to look at, where it keeps a history ([DeltaSink](io.DeltaSink.md#sverify.io.DeltaSink), [IcebergSink](io.IcebergSink.md#sverify.io.IcebergSink)). Default: the latest.


##### Returns


`Contract | None`  
The contract the last write recorded, or None if there is none.

`Default: Contract | None`  
the one this process wrote last.


##### Raises


`ValueError`  
A [version](types.Reading.md#sverify.types.Reading.version) for a sink that keeps no history.


------------------------------------------------------------------------


#### source()


The stored table as a versioned source, for the nodes reading the


Usage

``` python
source()
```


stored node.


##### Returns


`VersionedSource | None`  
A source that reads the sink, or None (the default): they read

what this process wrote.


------------------------------------------------------------------------


#### write()


Write one state of the node.


Usage

``` python
write(change)
```


##### Parameters


`change: SinkChange`  
The change since the last write, or the whole table (`change.replace`), with the contract to record.


##### Returns


`SinkWrite | None`  
What the write did, or None: then the refresh report says the

sink wrote `change.inserts` and `change.deletes`.
