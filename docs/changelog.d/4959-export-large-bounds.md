### Export refuses an integer bound a double would round

`report.to_substrait()` and `report.substrait_contract()` raise `ExportError` for a table condition with an integer bound over 2**53 (`max_rows`, `rows_per`), which the contract's double-typed numbers would have rounded to a different bound ([#4959](https://github.com/AlexanderNenninger/sverify/issues/4959)).
