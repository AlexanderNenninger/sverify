### One `sverify check` takes Python and SQL targets

`sverify check orders.py totals.sql --schema schema.yml` gives `--schema`, `--dialect` and `--semantics` to the `.sql` targets and checks the Python ones without them. A batch with no `.sql` target still rejects the flags ([#4941](https://github.com/AlexanderNenninger/sverify/issues/4941)).
