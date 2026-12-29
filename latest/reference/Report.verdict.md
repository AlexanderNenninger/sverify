## Report.verdict


What the checker proved: [PROVED](Verdict.md#sverify.Verdict.PROVED) (every postcondition holds and no


`Report.verdict: Verdict`


run raises), [PROVED_WITH_CHECKS](Verdict.md#sverify.Verdict.PROVED_WITH_CHECKS) (the same, but a run stops where a check of [assumed](types.Issue.md#sverify.types.Issue.assumed) fails on the data) or [UNPROVED](Verdict.md#sverify.Verdict.UNPROVED). With an observation (`sv.equivalent`), proved also means that no postcondition depends on what it ignores and that some engine's doubles meet it ([floats_unmet](Report.floats_unmet.md#sverify.Report.floats_unmet)). Under `semantics="substrait"` and `"duckdb"`, the portable profile's proof also carries over (`transfer` is empty).
