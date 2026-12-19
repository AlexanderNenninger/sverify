### Polars ROWS frames with offsets near 2⁶³

A `ROWS ... N FOLLOWING` frame with `N` near 2⁶³ wrapped past the largest
position on Polars and returned NULLs or an out-of-bounds error. The offset is
now capped at 2⁶², which already reaches the end of any partition
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359), U9).
