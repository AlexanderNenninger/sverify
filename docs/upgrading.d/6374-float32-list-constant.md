`ibis.array([t.f, 0.1])` of a `float32` column `f` and a constant that a `float32` can't hold
exactly stops with an `UnsupportedError`. Write `ibis.array([t.f.cast("float64"), 0.1])`
([#6374](https://github.com/AlexanderNenninger/sverify/issues/6374)).
