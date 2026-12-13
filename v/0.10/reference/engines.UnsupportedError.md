## engines.UnsupportedError


Sverify refuses the input: the SQL lift or the Ibis producer cannot


Usage

``` python
engines.UnsupportedError(
    *args,
    construct=None,
    sql=None,
)
```


read it, Lean's model does not cover it, or an engine or SQL dialect cannot run it. The message says which construct, and why.

The SQL lift, the Ibis producer, the SQL writer and the Polars translator raise subclasses of it, so `except sverify.errors.UnsupportedError` catches every refusal, whichever step made it. It is a `ValueError`.


## Attributes

| Name | Description |
|----|----|
| [construct](#construct) | The construct refused, as `"function md5"` for a function (its lower-case |
| [sql](#sql) | The SQL fragment the SQL lift refused, as the lift writes it (shortened): the |

------------------------------------------------------------------------


#### construct


The construct refused, as `"function md5"` for a function (its lower-case


`construct=construct`


name as the user writes it) and otherwise the SQL keywords in upper case (`"WITH RECURSIVE"`, `"IS DISTINCT FROM"`); None where the refusal names none.


------------------------------------------------------------------------


#### sql


The SQL fragment the SQL lift refused, as the lift writes it (shortened): the


`sql=sql`


innermost node being read, or the node a whole-query check found. None for the Ibis producer, and for a refusal about the query as a whole (its syntax, a clause).
