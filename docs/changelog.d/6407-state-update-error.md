### A failed DuckDB state update raises its own error

When a `DELETE` or `INSERT` failed inside a state update on DuckDB or was interrupted, sverify raised `Current transaction is aborted (please ROLLBACK)` in its place. It raises the first error now. The stored state was right before too ([#6407](https://github.com/AlexanderNenninger/sverify/issues/6407)).
