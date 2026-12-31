### Stricter checks behind maintained sums of doubles

A maintained `SUM`, `AVG` or statistical aggregate of doubles checks the
integers its engine adds up. Two of these checks had a gap that no supported
engine is known to reach: a failed row that was inserted and one that was
deleted could cancel
([#5877](https://github.com/AlexanderNenninger/sverify/issues/5877)), and a value
that overflowed to NULL was skipped or dropped before its check
([#5876](https://github.com/AlexanderNenninger/sverify/issues/5876)). A negative
result that rounds to zero is now `0.0` instead of `-0.0`, as in the proof
([#5875](https://github.com/AlexanderNenninger/sverify/issues/5875)); the two
are equal to every check.
