## testing.FlightLog


A Flight server that keeps tables as numbered batch logs in memory,


Usage

``` python
testing.FlightLog(
    location="grpc://127.0.0.1:0",
    *,
    keep=None,
    **kwargs,
)
```


the server [FlightSource](io.FlightSource.md#sverify.io.FlightSource) reads (the module's docstring has the protocol). It starts serving when created.


## Parameters


`location: str = ``"grpc://127.0.0.1:0"`  
Where to listen. Default: `"grpc://127.0.0.1:0"`, a free port (`port` says which).

`keep: int | None = None`  
The batches each table keeps; older ones are dropped after a [do_put](testing.FlightLog.md#sverify.testing.FlightLog.do_put). Default: None, all of them.

`**kwargs`  
Passed to `pyarrow.flight.FlightServerBase`, such as `middleware` for authentication.


## Attributes


`port`  
The port it listens on.

`id: str | None`  
The identity of this log, chosen when it starts: a server that numbers its batches from 1 again is another log. None for a log that names none, as a server of another make.

`keep`  
The batches each table keeps, or None for all of them.

`seq`  
The number of the last batch stored, over every table.

`tables: dict[str, tuple[pa.Schema, list[tuple[int, pa.RecordBatch]]]]`  
Each table's schema and its numbered batches, oldest first.


## Methods

| Name | Description |
|----|----|
| [do_get()](#do_get) | Stream the batches a ticket asks for: those of its [table](Node.table.md#sverify.Node.table) |
| [do_put()](#do_put) | Append each batch a client puts to the table its descriptor |
| [drop()](#drop) | Drop the batches of [table](Node.table.md#sverify.Node.table) numbered below `below`, as a |

------------------------------------------------------------------------


#### do_get()


Stream the batches a ticket asks for: those of its [table](Node.table.md#sverify.Node.table)


Usage

``` python
do_get(context, ticket)
```


numbered above `after` and up to `until`.


------------------------------------------------------------------------


#### do_put()


Append each batch a client puts to the table its descriptor


Usage

``` python
do_put(context, descriptor, reader, writer)
```


names, numbered in `seq`, and answer each with its number.


------------------------------------------------------------------------


#### drop()


Drop the batches of [table](Node.table.md#sverify.Node.table) numbered below `below`, as a


Usage

``` python
drop(table, below)
```


retention does.
