## openlineage.Query


A SQL query a job ran, with the datasets it read ([Events.queries](openlineage.Events.md#sverify.openlineage.Events.queries)).


Usage

``` python
openlineage.Query(
    job,
    run,
    sql,
    select,
    dialect,
    inputs,
    output,
)
```


## Attributes


`job: str`  
The job that owns the datasets, as `namespace/name`: a dbt model, or an Airflow task.

`run: str`  
Its run id.

`sql: str`  
The statement the [sql](types.Needed.md#sverify.types.Needed.sql) facet carries.

`select: str`  
The query in it: the statement itself, or the select a `create table as` or `create view as` wraps.

`dialect: str | None`  
The facet's [dialect](profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.dialect), else the scheme of its input datasets' namespace (`duckdb://shop.duckdb` is `duckdb`); None where neither names one.

`inputs: list[Upstream]`  
The input datasets the query reads, with their [schema](Node.schema.md#sverify.Node.schema) facets.

`output: Upstream | None`  
The dataset the job wrote, or None.


[sverify.verify](verify.md#sverify.verify) takes a [Query](openlineage.Query.md#sverify.openlineage.Query) as it takes a SQL string: the inputs' [schema](Node.schema.md#sverify.Node.schema) facets are its tables, and the dialect picks the lift.
