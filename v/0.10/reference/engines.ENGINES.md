## engines.ENGINES


The engines a [Connection](engines.Connection.md#sverify.engines.Connection) runs plans on: `"duckdb"` (the default) and


`engines.ENGINES: tuple[Engine, …] = _engines.LOCAL`


`"polars"`. Loop over it to run a plan on each, as the tests do. [sverify.engines.run](engines.run.md#sverify.engines.run) also takes `"spark"` or a Spark session.
