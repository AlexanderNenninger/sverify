## sql.dialect_of()


The [Dialect](sql.Dialect.md#sverify.sql.Dialect) named [dialect](profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.dialect) (an installed engine's, [DIALECTS](sql.DIALECTS.md#sverify.sql.DIALECTS):


Usage

``` python
sql.dialect_of(dialect)
```


`"duckdb"`, `"snowflake"`, `"spark"`), [dialect](profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.dialect) itself when it is one, or for None the default engine's (`sverify._engines.sql_dialect`).


## Raises


`ValueError`  
[dialect](profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.dialect) names no dialect.
