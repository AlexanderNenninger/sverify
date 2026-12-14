## engines.plan.mod_digits()


The type of `a % b` (D62): the larger scale and the fewer integer digits, as the


Usage

``` python
engines.plan.mod_digits(
    a,
    b,
)
```


remainder is smaller than either operand. None where an operand at the larger scale needs more than 38 digits, which the portable semantics refuses.
