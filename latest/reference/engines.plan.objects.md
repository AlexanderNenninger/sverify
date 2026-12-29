## engines.plan.objects()


The JSON objects of [plan](io.Stored.md#sverify.io.Stored.plan) (protobuf JSON, parsed): with `ordered`, in


Usage

``` python
engines.plan.objects(
    plan,
    ordered=False,
)
```


document order (an object before what it holds, siblings in turn), else in the walk's own order. The walk keeps its own stack, so a plan of any depth is read (#2760, \#2769), and is a plain loop, a list rather than a generator: per object a generator's resume costs more than the walk (#2855), and keeping document order costs a `reversed` per container, paid only by the walks whose result depends on it.
