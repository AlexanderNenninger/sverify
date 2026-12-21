### Input checks read a condition as `verify` read it

`Report.check_inputs` and a transform's input checks now read each requirement the same way the proof did. Before, they always read it under the portable semantics. Under `semantics="polars"`, `x % 2 != 1` is Polars's modulo, so a row with `x = -3` is refused: Polars gives `-3 % 2 = 1`, where the portable semantics gives -1. A SQL text condition is read as `verify` reads it too (#4623).
