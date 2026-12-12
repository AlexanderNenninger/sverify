### Polars checks run-time issues without Python

Polars's run-time checks no longer call Python for each batch. A row that
runs into an issue fails a native cast, which sverify raises as the same
error with the same message, on the streaming engine as on the in-memory one.
The checks of a plan cost about as much as the plan without them
([#3825](https://github.com/AlexanderNenninger/sverify/issues/3825)).
