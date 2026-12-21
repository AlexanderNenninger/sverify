### SQL lift: DuckDB's `~` and `!~` lift

The SQL lift reads DuckDB's regular expression operators `~` and `!~` as `regexp_matches` and its negation, as DuckDB does ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)). The lift used to refuse them because older SQLGlot releases read them as a full match ([SG-10](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/SG-10.json)). A Delta table's `regexp_like` CHECK constraint, which delta-rs stores as `~`, is now read as a fact.
