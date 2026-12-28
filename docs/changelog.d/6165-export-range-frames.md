### A `RANGE` frame over an integer key is exported to Substrait

`Report.to_substrait` exports a query with a `RANGE` frame and an offset over an integer key,
from SQL or Ibis, where a bound on the key proves it. From SQL it was refused, since the plan
carries a check of the frame's bound that Substrait has no function for
([#6165](https://github.com/AlexanderNenninger/sverify/issues/6165)). The export leaves the
check out only where the checker finds that no row can fail it, and lists the frame under
`unexercised` in the manifest, with the gap `ST-20`.

`Report.from_substrait` puts the check back. An export of such a frame without a bound on its
key, which 0.12.1 and earlier wrote from Ibis, now reads back as not proved. Verify its query
again with a bound, such as `requires={"t": [_.qty.between(0, 1000)]}`, and export it again.

`Report.from_substrait` now refuses a plan with an `offsetExpr` in a window's frame, which it read
as an offset of 0, and one with such a `RANGE` frame inside another expression, where the check
has no place. sverify writes neither.
