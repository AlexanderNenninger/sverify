## Report.needs


The preconditions the proof needs that [requires](ContractedTransform.md#sverify.ContractedTransform.requires) does not state,


`Report.needs: list[Needed]`


one [Needed](types.Needed.md#sverify.types.Needed) each: the table, the column, the comparison and the bound, the SQL, the condition ready for `requires=`, the runtime error it rules out and the fixes in words. These are the bounds sverify inferred (`infer_bounds`) and does not assume, so the list is empty unless `on_inferred="error"`. [suggested_requires](Report.suggested_requires.md#sverify.Report.suggested_requires) adds them to the stated preconditions.

    report = sv.verify(expr)
    if report.needs:
        report = sv.verify(expr, requires=report.suggested_requires)
