### An interrupt during a DuckDB state update keeps its own error

Fixed: Ctrl-C raised after the `COMMIT` of a DuckDB state update (`DuckDBStore.apply`) reached its roll-back, which then failed with "cannot rollback - no transaction is active" and hid the interrupt ([#6114](https://github.com/AlexanderNenninger/sverify/issues/6114)). The roll-back is attempted and its error ignored, and the interrupt is raised as it was.
