## Report.suggested_requires


The `requires=` mapping that states every precondition the proof


`Report.suggested_requires: dict[str, list[Condition]]`


uses: the stated ones and those sverify inferred ([needs](Report.needs.md#sverify.Report.needs), and the bounds `on_inferred="warn"` or `"ignore"` assumes), per input table, ready to pass to [verify](verify.md#sverify.verify) or to paste into a contract.
