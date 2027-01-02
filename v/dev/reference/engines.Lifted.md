## engines.Lifted


A query its front-end lifted ([SQLFrontEnd.lift](engines.SQLFrontEnd.md#sverify.engines.SQLFrontEnd.lift)): its plan and output


Usage

``` python
engines.Lifted(
    plan,
    schema,
    *,
    differences=(),
    context=None,
    partial_sums=dict(),
    typed_lists=frozenset()
)
```


schema, and what the reading states beside them. Each optional field's default claims nothing: no dialect difference, no context read, no partial sum.


## Parameter Attributes


`plan: dict[str, Any]`  
The Substrait plan, as protobuf JSON.

`schema: ibis.Schema`  
The query's output schema.

`differences: tuple[DialectDifference, …] = ()`  
Where the portable semantics reads the text differently from DuckDB (`sverify._dialect`).

`context: Mapping[str, Any] | None = None`  
The Ibis types of `sverify_context`'s columns where the plan reads it (D80): the caller supplies that input, one row, bound once per run.

`partial_sums: Mapping[str, tuple[tuple[str, str, str], …]] = dict()`  
The partial sums the plan states (`Surface.partial_sums`), by the width they raise past (`64 bits`, `38 digits`): the aggregate's name, the engine and the fact, by which a report names their issue (ruling 400).

`typed_lists: frozenset[str] = frozenset()`  
The list columns whose type the query gives, as `CAST([n] AS INTEGER[])` does, though the plan may not show it. The report gives any other computed list as a list of BIGINTs, and so for every column of a lift that leaves this out (ruling 675).
