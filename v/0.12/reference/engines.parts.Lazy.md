## engines.parts.Lazy


A weighted table the engine has not computed yet (a run's result,


Usage

``` python
engines.parts.Lazy(
    frame,
    schema,
    backend,
)
```


weights set on one, a state's rows as they lie): a frame and its Arrow schema. Nothing is added up in it; a merge writes it as a part.


## Methods

| Name | Description |
|----|----|
| [to_arrow()](#to_arrow) | The rows collected, for a reader that takes Arrow (a retention |

------------------------------------------------------------------------


#### to_arrow()


The rows collected, for a reader that takes Arrow (a retention


Usage

``` python
to_arrow()
```


view's snapshot fallback, \#4321).
