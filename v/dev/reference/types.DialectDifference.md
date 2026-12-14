## types.DialectDifference


A construct of the SQL text whose reference reading differs from DuckDB's.


Usage

``` python
types.DialectDifference(
    key, construct, sql, where, here, dialect, example, spellings
)
```


## Parameter Attributes


`key: str`  
The [Profile](profiles.Profile.md#sverify.profiles.Profile) field the lift read, or a `NATIVE` key: [float_to_int](sql.Dialect.md#sverify.sql.Dialect.float_to_int), `corr_degenerate` or `list_contains_null_needle` or `list_null_order`.

`construct: str`  
The construct's category, as [UnsupportedError.construct](errors.UnsupportedError.md#sverify.errors.UnsupportedError.construct) spells it: `function corr`, `CAST`.

`sql: str`  
The construct as written.

`where: str`  
`"the query"`, or the SQL condition the construct is in.

`here: str`  
What the portable semantics does.

`dialect: str`  
What DuckDB does.

`example: str`  
One input with both values.

`spellings: str`  
Spellings that mean the same under both semantics, if there are any.
