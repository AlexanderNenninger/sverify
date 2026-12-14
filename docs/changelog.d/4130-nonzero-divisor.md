### A division by a nonzero constant proves under an engine's semantics

Under an engine's own semantics (`semantics="duckdb"`, `"polars"`, `"spark"`), a plan whose every division is by a nonzero constant, such as `amount / 100`, no longer leaves `on_division_by_zero` open: no division there is by zero, and the meaning's `bases` names the option `"nonzero divisor"`. jaffle_shop's `stg_payments.not_null(amount)` is proved again, and the dbt demo proves 16 of its 36 tests ([#4130](https://github.com/AlexanderNenninger/sverify/issues/4130)).
