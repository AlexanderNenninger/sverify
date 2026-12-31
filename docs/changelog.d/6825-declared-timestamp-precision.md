### Snowflake: a source timestamp's precision from the YAML

`target/catalog.json` lists a Snowflake timestamp without its precision, so sverify-dbt read every such column with nanoseconds, and refused most functions of it. A source column whose YAML says `data_type: timestamp_ntz(6)`, or a lower precision, is now read as a timestamp in microseconds ([#6825](https://github.com/AlexanderNenninger/sverify/issues/6825)).

The proofs are wrong if the column does hold finer digits. The report names the assumption on each model that reads the column, and gives a source test that checks it. A model is refused where the catalog gives a finer precision than the YAML.

`DATETIME` is now read as the other name of `TIMESTAMP_NTZ` that it is. Without a precision, it was read in microseconds.
