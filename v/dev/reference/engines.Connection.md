## engines.Connection


Named Arrow tables, and the engine that runs plans over them.


Usage

``` python
engines.Connection(engine=None)
```


[sverify.connect()](connect.md#sverify.connect) makes one; the class is for type hints.

- `create(name, schema, rows)` and `put(name, table)` add a table; `get(name)` is the table as given, the input of every engine, and `rows(name)` its rows. A table may instead be one DuckDB reads where it is: a table format's files ([Scan](engines.Scan.md#sverify.engines.Scan)), or a table DuckDB holds, such as a view's state.
- `table(name)` is an Ibis table bound to it, through an Ibis DuckDB backend that views the Arrow tables. Contracts find a table's data and metadata through it, and Ibis's own `execute` works on it; `con.table(name).get_backend()` is the backend, for SQL of your own.
- [engine](io.Stored.md#sverify.io.Stored.engine) runs plans ([sverify.engines.run](engines.run.md#sverify.engines.run)) unless a call names another.


## Parameters


`engine: Engine | None = None`  
As [sverify.connect](connect.md#sverify.connect) takes it. Default: the engine `SVERIFY_ENGINE` names, or else the only one installed.


## Attributes


`engine: Engine`  
The engine that runs plans unless a call names another.


## Raises


`ValueError`  
[engine](io.Stored.md#sverify.io.Stored.engine) is unknown.


## Methods

| Name | Description |
|----|----|
| [create()](#create) | Add table [name](io.Secret.md#sverify.io.Secret.name) with [schema](Node.schema.md#sverify.Node.schema) (Ibis or Arrow) and [rows](io.Fact.md#sverify.io.Fact.rows) (tuples |
| [drop()](#drop) | Remove table [name](io.Secret.md#sverify.io.Secret.name); nothing happens if there is none. |
| [get()](#get) | Table [name](io.Secret.md#sverify.io.Secret.name) as it is held: an Arrow table, or a table DuckDB |
| [has()](#has) | Whether the connection has a table [name](io.Secret.md#sverify.io.Secret.name). |
| [put()](#put) | Add or replace table [name](io.Secret.md#sverify.io.Secret.name). An Arrow table is held without a copy, |
| [rows()](#rows) | The rows of table [name](io.Secret.md#sverify.io.Secret.name), as tuples in schema order, in the |
| [schema()](#schema) | The Arrow schema of table [name](io.Secret.md#sverify.io.Secret.name). |
| [table()](#table) | Table [name](io.Secret.md#sverify.io.Secret.name) as an Ibis table bound to the connection. Its schema is |

------------------------------------------------------------------------


#### create()


Add table [name](io.Secret.md#sverify.io.Secret.name) with [schema](Node.schema.md#sverify.Node.schema) (Ibis or Arrow) and [rows](io.Fact.md#sverify.io.Fact.rows) (tuples


Usage

``` python
create(name, schema, rows=())
```


in schema order), replacing any table of that name.


##### Parameters


`name: str`  
The table's name.

`schema: ibis.Schema | pa.Schema`  
Its schema, as an Ibis or Arrow schema. An Arrow schema can mark columns NOT NULL (`nullable=False`), which contracts use.

`rows: Iterable[tuple] = ()`  
Tuples in the schema's column order. Default: no rows.


------------------------------------------------------------------------


#### drop()


Remove table [name](io.Secret.md#sverify.io.Secret.name); nothing happens if there is none.


Usage

``` python
drop(name)
```


------------------------------------------------------------------------


#### get()


Table [name](io.Secret.md#sverify.io.Secret.name) as it is held: an Arrow table, or a table DuckDB


Usage

``` python
get(name)
```


reads where it is ([Native](engines.Native.md#sverify.engines.Native)).


------------------------------------------------------------------------


#### has()


Whether the connection has a table [name](io.Secret.md#sverify.io.Secret.name).


Usage

``` python
has(name)
```


------------------------------------------------------------------------


#### put()


Add or replace table [name](io.Secret.md#sverify.io.Secret.name). An Arrow table is held without a copy,


Usage

``` python
put(name, table)
```


except that second and millisecond timestamp columns are cast to microseconds; the cast also drops the schema's own metadata (each field keeps its metadata). The engines read `-0.0` as `0.0` and every NaN as one, as the model has them. A DuckDB connection registers the table with its Ibis backend.


##### Parameters


`name: str`  
The table's name.

`table: pa.Table | Native`  
Its contents, or a table DuckDB reads where it is (a [Scan](engines.Scan.md#sverify.engines.Scan) of files, a table it holds), which the Ibis backend views.


A table the checks refuse leaves the one already under [name](io.Secret.md#sverify.io.Secret.name) as it was, and so does an interrupt: the connection holds one of the two at every moment (#6151).


------------------------------------------------------------------------


#### rows()


The rows of table [name](io.Secret.md#sverify.io.Secret.name), as tuples in schema order, in the


Usage

``` python
rows(name)
```


table's order.


##### Raises


`KeyError`  
The connection has no table [name](io.Secret.md#sverify.io.Secret.name).


------------------------------------------------------------------------


#### schema()


The Arrow schema of table [name](io.Secret.md#sverify.io.Secret.name).


Usage

``` python
schema(name)
```


------------------------------------------------------------------------


#### table()


Table [name](io.Secret.md#sverify.io.Secret.name) as an Ibis table bound to the connection. Its schema is


Usage

``` python
table(name)
```


the Arrow table's, nullability included (DuckDB's view of it drops NOT NULL, which contracts read).


##### Parameters


`name: str`  
A table of the connection.


##### Returns


`ir.Table`  
The bound Ibis table.


##### Raises


`KeyError`  
The connection has no table [name](io.Secret.md#sverify.io.Secret.name).
