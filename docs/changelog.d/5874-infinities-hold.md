### A sum that adds `+inf` and `-inf` holds the node

A group whose doubles include `+inf` and `-inf` raised `ValueError` and stopped the job, on a first build and on a later
refresh. The node is now held, as for any other check that fails on a batch, and the sink keeps its rows
([#5874](https://github.com/AlexanderNenninger/sverify/issues/5874)). Such a node runs only with
`on_unproved="warn"` or `refresh(unverified=True)`.

`refresh(audit=True)` allows for the rounding of a sum of doubles by the size of the largest value. It took that value
from the rows before the batch, so a large value that the batch deleted could hide a difference. It now takes it from
the new rows ([#5830](https://github.com/AlexanderNenninger/sverify/issues/5830)).
