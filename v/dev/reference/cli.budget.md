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


This is the watchdog of a command-line entry point, and not for a library that embeds sverify: it takes the process's alarm signal and timer, and a block that does not stop in time ends the process (exit code 5), after `on_hard_stop` runs.

The time budget is `timeout`, else `SVERIFY_TIMEOUT`, else `default_timeout`; 0 turns it off. Past it the block stops. A finite budget needs the main thread, which alone receives the signal, and is refused elsewhere; a budget of 0 runs anywhere. The memory limit is not part of it: set `SVERIFY_MEMORY_LIMIT` (DuckDB's `memory_limit`, such as `"2GB"`) before the block's first DuckDB open.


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

`RuntimeError`  
The budget is finite and this is not the main thread.

`TimeoutError`  
The time budget ran out in the block.
