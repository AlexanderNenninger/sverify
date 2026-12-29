### A column no query names no longer stops the query, whatever its type

sverify leaves a column out of the plan if a plan can't hold its type and no part of the query names it. Three cases were missed, and now run:

- a column that is a list of structs, or a map with struct values. DuckDB and Spark refused the query with `needs one name per column in its baseSchema` ([#6515](https://github.com/AlexanderNenninger/sverify/issues/6515)).
- a `STRUCT` column in a source that an `sv.sql` step reads. The refresh was refused, though the same step in Ibis ran ([#6516](https://github.com/AlexanderNenninger/sverify/issues/6516)).
- a column whose Arrow type Ibis has no name for, such as a UUID. `Report.run` stopped with a `KeyError` ([#6517](https://github.com/AlexanderNenninger/sverify/issues/6517)).

A query that does read a list of structs is still refused, and the message now says that struct columns have no SQL form yet ([#94](https://github.com/AlexanderNenninger/sverify/issues/94)).

On Spark, a refresh with a filter still stops over a source with such a column ([#6533](https://github.com/AlexanderNenninger/sverify/issues/6533)).

On Polars, some stored results over such a table are computed again once after the upgrade, with the same rows. A refresh stops, and deletes nothing, where the source no longer has the rows ([Upgrading](upgrading.md)).
