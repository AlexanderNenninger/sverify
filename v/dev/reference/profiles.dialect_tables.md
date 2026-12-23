## profiles.dialect_tables()


The input tables of a query in [dialect](types.Reading.md#sverify.types.Reading.dialect), unbound, by name. Each value


Usage

``` python
profiles.dialect_tables(
    dialect,
    schemas,
)
```


of [schemas](ContractedTransform.md#sverify.ContractedTransform.schemas) is an Ibis schema or table, or a mapping of column names to types, with a type name read as the dialect names it: `"TIMESTAMP"` has no zone in DuckDB's SQL and is an instant in Spark's. A name may end in `NOT NULL`. `sverify.verify(dialect=)`, `sverify check --schema`, the OpenLineage reader and sverify-dbt read type names this way (#4943).


## Raises


`ValueError`  
The dialect does not name a type, or no installed package reads the dialect.
