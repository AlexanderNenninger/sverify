## profiles.SQLFrontEnd


The SQL an engine's package reads (#1362): the dialect's SQLGlot name and


Usage

``` python
profiles.SQLFrontEnd(
    read,
    lift,
    assumes="",
    types=None,
)
```


the lift of its text to a plan. The front-end decides what the SQL means, so it is part of the trusted base (`docs/trusted-base.md`), and the package that provides it provides the engine's profile too.


## Parameter Attributes


`read: str`  
The SQLGlot `read=` name, which is also the dialect's name in `sverify.sql(dialect=)` and `sverify check --dialect`. It names a dialect SQLGlot knows: sverify parses the text with it before the lift, to find the tables a query reads before any schema is known and to split a `.sql` file into statements. A dialect SQLGlot lacks subclasses the closest one, which SQLGlot registers under its class name in lower case.

`lift: Callable[[str, Mapping[str, Any], str], Any]`  
`lift(query, schemas, semantics)`: the plan of `query` over the Ibis schemas [schemas](ContractedTransform.md#sverify.ContractedTransform.schemas) (by table name), under the profile [semantics](io.Stored.md#sverify.io.Stored.semantics) names, as what `sverify.sql_lift.Lifted` is. Sverify reads its `.plan` (protobuf JSON), `.schema` (Ibis), `.differences` (where the reading differs from DuckDB's), `.context` (the Ibis types of the context columns the plan reads, None for none) and, where it has one, `.partial_sums` (the partial sums the plan states, which a report names). It reads the semantics its dialect has and refuses any other by name ([Unsupported](sql.Unsupported.md#sverify.sql.Unsupported), or `ValueError` for a name it does not know), never by reading the query as another dialect.

`assumes: str = ``""`  
The engine version and settings the reading assumes, as a report names them after the front-end (`Spark 4.3.0, spark.sql.ansi.enabled=true, …`): what the SQL means where they differ from the engine's defaults.

`types: Any = None`  
Ibis's type mapper of the dialect (`DuckDBType`), which reads the type names of a schema file (`sverify check FILE.sql --schema`) as the dialect names them: `INT8` is DuckDB's BIGINT and Spark's TINYINT. None reads them as `sverify.verify(tables=)` does.
