## within()


A tolerance for `equivalent(floats=...)`: two doubles are equal when


Usage

``` python
within(
    *,
    abs=None,
    rel=None,
    ulps=None,
)
```


they are at most [abs](types.Within.md#sverify.types.Within.abs) apart, at most `rel · max(|x|, |y|)` apart, or at most [ulps](types.Within.md#sverify.types.Within.ulps) units in the last place apart (any one suffices). Each is named, as in [approx](approx.md#sverify.approx): `within(abs=0.01)`.

A tolerance with smaller bounds refines one with larger bounds; tolerances on different bounds ([abs](types.Within.md#sverify.types.Within.abs) and [rel](types.Within.md#sverify.types.Within.rel)) are incomparable.
