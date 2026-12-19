### Stored contracts read only well-formed counts, formats and tolerances

Stored contracts now read back exactly as they were written, or raise
([#4354](https://github.com/AlexanderNenninger/sverify/issues/4354)):

- A `max_rows` or `rows_per` count above 2^53 in a Substrait plan's manifest
  now reads back as itself instead of being rounded to a double. A count that
  is not a whole number raises.
- A malformed float tolerance in a manifest now raises. Before, it silently
  became the plan's own bound.
- A contract `format` that is a Boolean, a fraction, or below 1 raises, in a
  sink's contract record and in a Substrait manifest.
- `within` rejects a Boolean bound and a fractional `ulps`.
