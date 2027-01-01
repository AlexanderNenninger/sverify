# The Report and the trust path

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>

[verify](../reference/verify.md#sverify.verify) returns a report you could give an auditor. It says what was assumed, what was proved, and what was not proved and why. For each engine, it says what supports the claim that the proof holds there.


# Proving a plan

`sv.verify(plan, requires=..., ensures=...)` proves a plan from its inputs' schemas and the preconditions you state, and so does `@sv.transform(...)`. Sverify reads no row. The result is a [Report](../reference/Report.md#sverify.Report):

``` python
# skip: a template: expr and the contract are the reader's
report = sv.verify(expr, requires={"orders": [...]}, ensures=[...])
print(report)          # the contract in plain words: what holds, what each run checks, what is not proved
print(report.details())  # the whole report, with the semantics, the evidence per engine and the routes
report.verdict == Verdict.PROVED          # True when everything holds
```

Sverify refuses a transform whose contract is not proved when the transform is applied. The error is a [VerificationError](../reference/errors.VerificationError.md#sverify.errors.VerificationError), with the report as `e.report`. Pass `on_unproved="check"` for a run-time check instead, or `"warn"` for a warning.


# What a report holds

- The verdict. `report.verdict` is a [sverify.Verdict](../reference/Verdict.md#sverify.Verdict) with three values. It is [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) when all of these hold:
  - every postcondition holds, under the observation where `ensures` states one;
  - no runtime error is possible in the portable semantics. A run may still stop at a limit of its engine, on a check that the route to the engine lists, such as an `AVG` whose sum passes the largest double;
  - no needed precondition is missing;
  - the chosen tolerance is one some engine's doubles meet;
  - under `semantics="substrait"`, Substrait allows nothing more than the portable semantics at any option the plan reads, so the proof holds under Substrait's profile;
  - the report assumes nothing that a run checks on the data.

  `proved_with_checks` is the same with `report.assumed` non-empty. Every run that finishes satisfies the postconditions, and a run stops where a check fails on the data. A check also covers an error that is possible only where the check fails, such as the product in `SUM(i) * 0.1` ([SUM overflow](../semantics/portable-semantics.md#sum-overflow)). Anything else is [unproved](../reference/Report.unproved.md#sverify.Report.unproved). `bool(report.verdict)` raises `TypeError`, so compare the value you expect. `str(report)` starts with the verdict in words: [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved), `proved with checks:` and the number of assumptions a run checks, or `NOT proved:` and what is missing, counted.
- The assumptions. `report.requires` lists the preconditions per input table: the ones you stated and the ones sverify inferred and assumed. `report.assumed` lists the `SUM`s assumed to fit their type and the operations on finite doubles assumed to stay finite, which the run checks on the data. `report.needs` lists the preconditions the proof needs and you have not stated, each with the condition ready for `requires=`.
- The postconditions. `report.ensures` has one entry per postcondition: its label, whether it is proved, what the checker found, a counterexample where one was found, and the preconditions that would prove it ([needs](../reference/Report.needs.md#sverify.Report.needs)).
- The runtime errors. `report.issues` lists the errors the checker could not rule out (division by zero, overflow, a bad cast), each with the operation and its fix. `report.errors` lists those an engine fails on.
- What is known about the output. `report.facts` holds facts per column. `report.output` holds the types, not nullable where a column is never NULL. `report.rows` is a bound on the output's rows from the inputs' row caps.
- The semantics. `report.semantics` is the profile the proof is under ([Verifying: the two paths](verifying.md)).
- The lenses. `report.lenses` is what the result's consumer observes. By default that is rows as a multiset and doubles within the plan's bound; `ensures` can state otherwise with `sv.equivalent(...)`. The lenses print with the bound (`equivalent(elements='multiset', floats=plan, ≤ 1.2e-10, zeros='canon')`). Every component's default is in [the default observation](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#the-default-observation).
- Determinism. `report.deterministic` is false in two cases. Rows may tie in the order of a window, an ordered aggregate or a `LIMIT`. Or the portable semantics leaves a value open: the median of doubles, or which member of a class of doubles a `DISTINCT`, a group key, `MIN`, `MAX`, `MODE` or `QUANTILE_DISC` keeps. The proof then holds for every choice. `report.notes` names where the choices stay open and the key that would close the ties.


# What each claim rests on

Each claim in a report names its support, so you can check it without a search:

- A proved postcondition, or a runtime error ruled out, rests on the checker's run on this plan. The checker's soundness rests on theorems Lean's kernel checks ([the proofs](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md)). [The trusted base](trusted-base.md) lists everything a result rests on: those theorems, and beyond them the parser and writer, the engines' execution and the facts.
- An assumption is named in the report, and checked on the data before each run.
- For each engine that no run has taken the plan to, and that has evidence and no problem with the plan, `report.details()` prints one `evidence:` line, after the `semantics:` line. `str(report)` is the contract in plain words, and leaves both out, so log [details()](../reference/Report.details.md#sverify.Report.details) where an audit needs them. The line gives the plan's class on that engine, and whether the engine's agreement with the portable semantics is proved from the engine's profile ([proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved)) or `tested`, with the reason. It names the engine facts behind it, which the [ledgers](../ledgers/) list with their evidence.

``` text
semantics: portable
evidence: duckdb exact, proved on duckdb's model (facts duckdb-R6)
evidence: polars exact, proved by ... on polars's model (facts polars-sum-int)
evidence: spark shim, proved by ... on spark's model (facts spark-sum-int, spark-exec-parallel)
```

[Row caps](../examples/how-to-bounds.md#row-caps) shows such a report in full, with the names of the proofs.


# Running a proved plan

A report runs nothing. `report.run(con, engine)` runs the plan it checked, in four steps:

1.  It chooses a route to the engine and records it in `report.routes`.
2.  It checks the tables against the schema the plan was proved for: a missing column, a changed type, a NULL in a non-null column, an integer outside its declared width.
3.  It checks the preconditions on the data, and refuses a batch that breaks one ([PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError)).
4.  It runs the plan on that route.

An entry in `report.routes` says which route a run took, not that its input passed: a batch refused in step 2 or 3 leaves its route recorded.

`report.run` refuses a plan that is not proved ([UnverifiedRunError](../reference/errors.UnverifiedRunError.md#sverify.errors.UnverifiedRunError)), unless you pass `unverified=True`. A plan whose only unproved postconditions are `on_unproved="check"` runs without it: the run checks them on the output. `report.to_json()` writes the report for another tool, and `report.to_substrait()` exports the proved plan with its contract.

[Contracts](../examples/how-to-contracts.md) shows reports in full. [The raise set](rejections.md) lists where a plan may raise and how a report names what it needs.
