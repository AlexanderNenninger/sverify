## cli.budget()


Bound the block as `sverify check` bounds a call: by a time budget.


Usage

``` python
cli.budget(
    timeout=None,
    *,
    default_timeout=DEFAULT_TIMEOUT,
    on_hard_stop=None,
)
```


The time budget is `timeout`, else `SVERIFY_TIMEOUT`, else `default_timeout`; 0 turns it off. Past it the block stops, and a process that does not stop in time is ended after `on_hard_stop` runs. Off the main thread the block runs with no time budget, and no error says so: the budget needs a signal, which only the main thread receives. The memory limit is not part of it: set `SVERIFY_MEMORY_LIMIT` (DuckDB's `memory_limit`, such as `"2GB"`) before the block's first DuckDB open.


## Parameters


`timeout: float | None = None`  
Seconds, or None for the environment's and then the default.

`default_timeout: float = DEFAULT_TIMEOUT`  
The seconds where neither `timeout` nor `SVERIFY_TIMEOUT` is set.

`on_hard_stop: Callable[[], None] | None = None`  
Called before the process is ended, when the block does not stop after its budget.


## Raises


`ValueError`  
`SVERIFY_TIMEOUT` is not a number.

`TimeoutError`  
The time budget ran out in the block.
