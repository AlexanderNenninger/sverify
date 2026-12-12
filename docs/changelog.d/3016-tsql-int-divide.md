### T-SQL lift: integer `/`

`sv.sql(..., dialect="tsql")` from the unpublished `sverify-fabric` package
(#3016) reads `/` of `int` and `bigint`. It truncates toward zero and raises
by zero and at `MIN / -1`, as the Fabric Warehouse does
(`fabric-int-divide`). `/` of any other type is refused, naming #3016.
