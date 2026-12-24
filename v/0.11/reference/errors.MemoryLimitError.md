## errors.MemoryLimitError


A step ran out of the memory sverify or the engine allows it (#783):


Usage

``` python
errors.MemoryLimitError(
    message,
    *,
    stage,
    limit,
    setting,
)
```


the checker past its cap during a proof, or DuckDB past its `memory_limit` during a run or a refresh. A refresh that raises it commits nothing. The engine's own exception is the `__cause__`. A `MemoryError`.


## Attributes

| Name | Description |
|----|----|
| [limit](#limit) | The limit in force, as text (`"2.0 GiB"`, `"4096 MB"`). |
| [setting](#setting) | The setting that raises the limit: `SVERIFY_MEMORY_LIMIT` (the data's |
| [stage](#stage) | Where it ran out: `"proof"`, `"run"` or `"refresh"`. |

------------------------------------------------------------------------


#### limit


The limit in force, as text (`"2.0 GiB"`, `"4096 MB"`).


`limit=limit`


------------------------------------------------------------------------


#### setting


The setting that raises the limit: `SVERIFY_MEMORY_LIMIT` (the data's


`setting=setting`


engine) or `SVERIFY_CHECKER_MEMORY_MB` (the checker).


------------------------------------------------------------------------


#### stage


Where it ran out: `"proof"`, `"run"` or `"refresh"`.


`stage=stage`
