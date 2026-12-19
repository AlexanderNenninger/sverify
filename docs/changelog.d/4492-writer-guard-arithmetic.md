### Guarded SQL checks text and time bounds as the reference does

Guarded SQL now raises for a `substring` offset outside `[-2³², 2³²)` even with a zero length or a literal start, and stays NULL for a NULL string. Four guards that raised where the reference gives a value now give it:
- `repeat` of a hugely negative count gives `''`.
- On Spark, `repeat('', n)` with a count past 2³¹ gives `''`.
- A `time_bucket` whose width is close to 2⁶³ microseconds gives its bucket.
- A NULL timestamp minus the least interval gives NULL.

([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492))
