### A virtual table's timestamp cells have their column's precision

The checker reads a timestamp cell of a virtual table in its column's unit
([#4077](https://github.com/AlexanderNenninger/sverify/issues/4077)). A
`precision_timestamp(9)` column's cells are counts of nanoseconds at precision 9, and the
written plan keeps them at that precision. A cell of another precision than its column's
is refused with `VALUES column … cannot hold …`. Before, a plan from another producer whose
cell in a nanosecond column was labelled microseconds, or used the older `timestamp`
literal, was accepted and its count read as nanoseconds, a factor of 1,000 off. A literal
finer than microseconds in an expression is still refused, now with the nanosecond
timestamps' message ([D61](decisions.md#d61-timestamp-precisions)).
