## engines.Dialect


SQL syntax and semantics of one engine.


Usage

``` python
engines.Dialect(
    name,
    guards=True,
    issue_free=False,
    finite=True,
    orders_text=False,
    decimals=False
)
```


Every hook takes SQL text for its operands (each already self-contained, e.g. parenthesised) and returns SQL text. The defaults are ANSI SQL; subclasses override what their engine writes differently and raise [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) for what it cannot do.

Name a dialect where SQL is written (`"duckdb"`, `"snowflake"`, `"spark"`); [sverify.sql.dialect_of](sql.dialect_of.md#sverify.sql.dialect_of) gives its object, as each engine's plugin provides it ([ProfilePlugin.dialect](profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.dialect)). This is [sverify.engines.Dialect](engines.Dialect.md#sverify.engines.Dialect). Its fields ([name](io.Secret.md#sverify.io.Secret.name), [guards](sql.Dialect.md#sverify.sql.Dialect.guards), [finite](sql.Dialect.md#sverify.sql.Dialect.finite), [decimals](sql.Dialect.md#sverify.sql.Dialect.decimals)) are public; its SQL-writing methods change whenever a function lands, so they and subclassing are outside the 1.x promise (`docs/stability.md`).


## Attributes


`name: str`  
The engine's name, used in [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) messages.
