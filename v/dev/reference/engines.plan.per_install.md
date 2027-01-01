## engines.plan.per_install()


`functools.lru_cache(maxsize)` for a function that reads an engine's record, its


Usage

``` python
engines.plan.per_install(maxsize)
```


SQL front-end, or one of the checker's tables: it is asked again once an engine, a manifest or the checker has changed (`installed_at`). A plain cache there keeps an answer of an engine that is gone, and a lifted plan kept that way was called proved.

Don't call the function while the engine's own module loads: it looks up the installed engines, which loads that module again. It is for functions, not for methods: `self` isn't bound, and the call raises `TypeError`.


## Parameters


`maxsize: int`  
How many calls to keep, as `functools.lru_cache` takes it.


## Returns


`Callable[[Callable[P, R]], _PerInstall[P, R]]`  
A decorator. The function it gives has `cache_clear`.
