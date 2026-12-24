## io.FlightSource


A table of a numbered batch log on an Arrow Flight server, such as


Usage

``` python
io.FlightSource(
    location, table, *, name=None, schema=None, credentials=None, timeout=30.0
)
```


[FlightLog](testing.FlightLog.md#sverify.testing.FlightLog) (the module's docstring has the protocol).

The cursor is `{"seq": n, "floor": f}`, the number of the last batch read, the server's floor at that read and, where the server names its log, the log's identity. Each refresh streams the batches after `n` ([do_get](testing.FlightLog.md#sverify.testing.FlightLog.do_get)) and appends them; the batches below the server's floor, dropped past its retention, come back as deletes. A restarted job resumes at a cursor its sink recorded ([restore](io.Source.md#sverify.io.Source.restore)) unless the server dropped batches since: their rows can't be read as deletes any more, so the job reads the whole log again. The refresh report states what this rests on: the server numbers batches in order of arrival, never changes one, drops only whole batches below its floor, and names a new log when it numbers batches from 1 again. `refresh(audit=True)` reads the batches up to the cursor again and compares.


## Parameters


`location: str`  
The server, such as `"grpc://pi3:8815"`.

`table: str`  
The table's name on the server.

`name: str | None = None`  
The table's name in the plans that read it. Default: [table](Node.table.md#sverify.Node.table).

`schema: pa.Schema | None = None`  
The table's schema. With it, contracts are proved without asking the server, and a log that starts empty works. Default: the first batch's.

`credentials: str | Secret | None = None`  
The bearer token, by name or reference ([sverify.io.Secret](io.Secret.md#sverify.io.Secret), such as `"env:FLIGHT_TOKEN"`), read at each connection and sent as the `authorization` header, and named in the refresh's [credentials](Node.credentials.md#sverify.Node.credentials) as every source's are. A token goes over `grpc+tls://`, or over `grpc://` to this machine only: plain `grpc://` to another host is refused, unless `SVERIFY_ALLOW_CLEARTEXT=1` says the network is private. Default: None.

`timeout: float = ``30.0`  
Seconds a call may take. Default: 30.


## Examples

``` python
import pyarrow as pa
import pyarrow.flight as fl
import sverify as sv
from sverify.io.flight import FlightLog, FlightSource

server = FlightLog()
client = fl.connect(f"grpc://127.0.0.1:{server.port}")
writer, _ = client.do_put(
    fl.FlightDescriptor.for_path("samples"),
    pa.schema([("host", pa.string()), ("cpu", pa.float64())]),
)
writer.write_table(pa.table({"host": ["a"], "cpu": [0.5]}))
writer.close()


@sv.transform()
def busy(samples):
    return samples.filter(samples.cpu > 0.25)


node = busy(FlightSource(f"grpc://127.0.0.1:{server.port}", "samples"))
node.refresh()
```


## Methods

| Name | Description |
|----|----|
| [read()](#read) | The batches the server numbered after `since`'s as inserts, and |
| [reread()](#reread) | The server's batches up to `cursor`, for `refresh(audit=True)`. |
| [restore()](#restore) | The table as of `cursor`, a cursor a sink recorded in an earlier |

------------------------------------------------------------------------


#### read()


The batches the server numbered after `since`'s as inserts, and


Usage

``` python
read(since)
```


those it dropped since as deletes; None when there are neither.


------------------------------------------------------------------------


#### reread()


The server's batches up to `cursor`, for `refresh(audit=True)`.


Usage

``` python
reread(cursor)
```


------------------------------------------------------------------------


#### restore()


The table as of `cursor`, a cursor a sink recorded in an earlier


Usage

``` python
restore(cursor)
```


process: the batches up to it, or None if the server dropped batches since (their rows would never come back as deletes).
