## engines.SQLFrontEnd


The SQL an engine's package reads: the dialect's SQLGlot name and


Usage

``` python
engines.SQLFrontEnd(
    read,
    lift,
    *,
    assumes="",
    types=None,
)
```


the lift of its text to a plan. The front-end decides what the SQL means, so it is part of the trusted base (`docs/trusted-base.md`), and the package that provides it provides the engine's profile too.

Sverify finds the front-end by [read](odcs.read.md#sverify.odcs.read), and refuses a dialect that no installed plugin reads, naming those that are installed. It passes the lift only the schemas of the tables the query reads. It calls the lift under `"portable"` or under the plugin's engine's semantics, which it accepts only where the plugin brings a profile. It refuses any other semantics before the lift runs. Every report names the front-end's package, its version and [assumes](types.Reading.md#sverify.types.Reading.assumes).

The lift keeps the rest. For every query it lifts, the plan's value under the semantics it is given is what the engine computes for the text. Where the two differ, it translates the construct into one whose value is the engine's, or refuses it with [UnsupportedError](errors.UnsupportedError.md#sverify.errors.UnsupportedError), naming the construct and what to write instead. It refuses a semantics it does not read with `ValueError`. `docs/build-an-engine-plugin.md` builds a front-end with its tests.


## Parameter Attributes


`read: str`  
The SQLGlot `read=` name, which is also the dialect's name in `sverify.sql(dialect=)` and `sverify check --dialect`. It names a dialect SQLGlot knows: sverify parses the text with it before the lift, to find the tables a query reads before any schema is known and to split a `.sql` file into statements. A dialect SQLGlot lacks subclasses the closest one, which SQLGlot registers under its class name in lower case.

`lift: Callable[[str, Mapping[str, Any], str], Lifted]`  
`lift(query, schemas, semantics)`: the [Lifted](engines.Lifted.md#sverify.engines.Lifted) query, its plan over the Ibis schemas [schemas](ContractedTransform.md#sverify.ContractedTransform.schemas) (by table name) under the profile [semantics](io.Stored.md#sverify.io.Stored.semantics) names, with its [plan](io.Stored.md#sverify.io.Stored.plan), [schema](Node.schema.md#sverify.Node.schema), [differences](engines.Lifted.md#sverify.engines.Lifted.differences), [context](engines.Lifted.md#sverify.engines.Lifted.context), [partial_sums](engines.Lifted.md#sverify.engines.Lifted.partial_sums) and [typed_lists](engines.Lifted.md#sverify.engines.Lifted.typed_lists). Sverify calls it with [semantics](io.Stored.md#sverify.io.Stored.semantics) the plugin's engine or `"portable"` and refuses any other before the lift; the lift may refuse `"portable"` ([Unsupported](sql.Unsupported.md#sverify.sql.Unsupported)), never by reading the query as another dialect.

`assumes: str = ``""`  
The engine version and settings the reading assumes, as a report names them after the front-end (`Spark 4.3.0, spark.sql.ansi.enabled=true, …`): what the SQL means where they differ from the engine's defaults. Name every version and setting the reading depends on. Empty: the reading depends on none.

`types: Any = None`  
Ibis's type mapper of the dialect (`DuckDBType`), which reads the type names of a schema file (`sverify check FILE.sql --schema`) as the dialect names them: `INT8` is DuckDB's BIGINT and Spark's TINYINT. None reads them as `sverify.verify(tables=)` does.
