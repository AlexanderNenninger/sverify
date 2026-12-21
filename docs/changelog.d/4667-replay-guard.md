### Spark replay: settings set mid-file and three more run-time errors are judged

The Spark replay now reads a golden file's own `SET` statements, and skips the queries after one that puts a setting off what the Spark profile or the lift assumes, as it already did for a file's `--SET`. It also compares the model's raise with Spark's for `CAST_OVERFLOW`, `NUMERIC_VALUE_OUT_OF_RANGE` and `REMAINDER_BY_ZERO`, each with its engine fact ([#4667](https://github.com/AlexanderNenninger/sverify/issues/4667)).
