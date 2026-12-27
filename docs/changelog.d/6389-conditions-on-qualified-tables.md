### Fixed: a SQL condition on a schema-qualified table is read

`requires={"shop.orders": ["k > 0"]}` was refused with `Column 'k' could not be resolved`, and so was a condition on a table whose key is quoted, such as `'"my orders"'` ([#6389](https://github.com/AlexanderNenninger/sverify/issues/6389)). `requires` now takes every key that `tables` takes.
