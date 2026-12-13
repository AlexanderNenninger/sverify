## engines.ENGINES


The engines a [Connection](engines.Connection.md#sverify.engines.Connection) runs plans on: every installed plugin whose


`engines.ENGINES: tuple[Engine, …] = _engines.LOCAL`


runtime is local, such as `"duckdb"` and `"polars"` with their extras; the default is the one whose plugin says it is. Loop over it to run a plan on each, as the tests do. [sverify.engines.run](engines.run.md#sverify.engines.run) also takes `"spark"` or a Spark session.
