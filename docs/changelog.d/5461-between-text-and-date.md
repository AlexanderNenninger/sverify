### DuckDB SQL: `BETWEEN` of two texts and a date is refused

`'2024-02-29' BETWEEN '2024-01-01' AND due` was read, where `due` is a `DATE`, `TIME` or `TIMESTAMP`. DuckDB refuses to run it. Cast the text: `DATE '2024-02-29' BETWEEN …` ([#5461](https://github.com/AlexanderNenninger/sverify/issues/5461)).
