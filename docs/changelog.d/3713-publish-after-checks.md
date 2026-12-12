### Releases publish after every install check, engine packages first

A release uploads to PyPI only after its install checks pass, and uploads `sverify-duckdb`, `sverify-polars` and `sverify-spark` before `sverify` and `sverify-dbt`, which pin them. A failed upload no longer leaves a `sverify` on PyPI whose pins can't install ([#3713](https://github.com/AlexanderNenninger/sverify/issues/3713), [#3714](https://github.com/AlexanderNenninger/sverify/issues/3714)).
