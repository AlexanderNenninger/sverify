### Breaking: a run returns the report's types for the numbers inside a list or a struct

`Report.run` returned an `INTEGER[]` column of a source as a list of `BIGINT` on Polars and Spark, where `report.output` says `INTEGER`. The run now gives the numbers inside a list, a struct or a map the types in the report, on every engine. A number that doesn't fit its type raises an error. What a sink stores doesn't change ([#6737](https://github.com/AlexanderNenninger/sverify/issues/6737)).
