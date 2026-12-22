### `sv.approx` moves a decimal's bound exactly

`sv.approx` moved the bound of a decimal or an integer column in doubles. A double can't hold
every whole number above 2⁵³, so the bound less its tolerance could be rounded past what the
tolerance allows:
`sv.approx(_.h >= 2**53 + 1, abs=0.0)` was proved of a column that holds 2⁵³. The bound on an
integer or a decimal column is now exact, and a tolerance is read as you write it, so
`abs=0.29` is 29/100. A `Decimal` bound, such as
`sv.approx(_.price >= Decimal("1.10"), abs=0.01)`, raised a `TypeError` and is now read
([#5144](https://github.com/AlexanderNenninger/sverify/issues/5144)).
