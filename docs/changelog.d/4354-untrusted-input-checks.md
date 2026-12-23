### Stricter reading of tolerances, OpenLineage events and plans

- `within` refuses a Boolean bound and a fractional `ulps`.
- The OpenLineage readers count an assertion as passed only when its `success` is `true`; a string `"false"` no longer reads as a pass. A JSON Lines file whose strings hold U+2028 now reads.
- A Substrait plan with a `precisionTime` finer than microseconds, or a decimal literal that is not base64, is refused, as the checker refuses it.
- A suggested condition on a column named like a Python keyword (`class`) is written `_['class']`.

([#4354](https://github.com/AlexanderNenninger/sverify/issues/4354))
