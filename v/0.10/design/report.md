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
main .ledger-meta {
  font-style: italic; font-size: 0.9em; color: var(--bs-secondary-color, #6c757d);
}
main .ledger-meta p { margin-bottom: 0.75rem; }
</style>

[verify](../reference/verify.md#sverify.verify) hands back a report you could give an auditor: what was assumed, what was proved, what was not and why, and for each engine what the proof's reach there rests on.


# Proving, before any data

`sv.verify(plan, requires=..., ensures=...)` and `@sv.transform(...)` prove a plan from its inputs' schemas and the preconditions you state. No row is read. The result is a [Report](../reference/Report.md#sverify.Report):

``` python
# skip: a template: expr and the contract are the reader's
report = sv.verify(expr, requires={"orders": [...]}, ensures=[...])
print(report)          # the contract in plain words: what holds, what each run checks, what is not proved
print(report.details())  # the whole report, with the semantics, the evidence per engine and the routes
report.verdict == Verdict.PROVED          # True when everything holds
```

A transform whose contract is not proved is refused when it is applied ([VerificationError](../reference/errors.VerificationError.md#sverify.errors.VerificationError), with the report as `e.report`), unless `on_unproved="check"` or `"warn"` asks for a run-time check or a warning instead.


# What a report holds

- The verdict. `report.verdict` is a [sverify.Verdict](../reference/Verdict.md#sverify.Verdict): [proved](../reference/types.Meaning.md#sverify.types.Meaning.proved) when every postcondition holds, under the observation where `ensures` states one, no runtime error is possible, no needed precondition is missing, the chosen tolerance is one some engine's doubles meet, and, under `semantics="substrait"`, the reference's proof carries over, and the report assumes nothing that a run checks on the data. `proved_with_checks` is the same with `report.assumed` non-empty: every run that finishes satisfies the postconditions, and a run stops where a check fails on the data. Anything else is [unproved](../reference/Report.unproved.md#sverify.Report.unproved). `bool(report.verdict)` raises `TypeError`: compare the value you expect. `str(report)` starts with the verdict in words: [proved](../reference/types.Meaning.md#sverify.types.Meaning.proved), `proved with checks:` and the number of assumptions a run checks, or `NOT proved:` and what is missing, counted.
- The assumptions. `report.requires` lists the preconditions per input table, the ones you stated and the ones sverify inferred and assumed; `report.assumed` the `SUM`s assumed to fit their type, which the run checks on the data; `report.needs` the preconditions the proof needs and you have not stated, each with the condition ready for `requires=`.
- The postconditions. `report.ensures` has one entry per postcondition: its label, whether it is proved, what the checker found, a counterexample where one was found, and the preconditions that would prove it ([needs](../reference/Report.needs.md#sverify.Report.needs)).
- The runtime errors. `report.issues` lists the errors the checker could not rule out (division by zero, overflow, a bad cast), each with the operation and its fix; `report.errors` those an engine fails on.
- What is known about the output. `report.facts` per column, `report.output` (the types, not nullable where never NULL), `report.rows` (a bound on the output's rows from the inputs' row caps).
- The semantics. `report.semantics` is the profile the proof is under ([Verifying: the two paths](verifying.md)).
- The lenses. `report.lenses` is what the result's consumer observes: rows as a multiset and doubles within the plan's bound unless `ensures` states otherwise with `sv.equivalent(...)`, and it prints the bound (`equivalent(elements='multiset', floats=plan, ≤ 1.1e-10, zeros='canon')`). Every component's default is in [the default observation](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/core-semantics.md#the-default-observation).
- Determinism. `report.deterministic` is false when rows may tie in the order of a window, an ordered aggregate or a `LIMIT`, or the reference leaves a value open (the median of doubles, which member of a class of doubles a `DISTINCT`, a group key, `MIN`, `MAX` or `QUANTILE_DISC` keeps): the proof then holds for every choice, and `report.notes` names where they stay open and the key that would close the ties.


# Following a verdict to its warrant

Each claim in a report says what it rests on, so a reader can check it without a search:

- A proved postcondition or a runtime error ruled out rests on the checker's run on this plan, and the checker's soundness rests on theorems Lean's kernel checks ([the proofs](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/proofs.md)). [The trusted base](trusted-base.md) lists everything a result rests on: those theorems, and beyond them the parser and writer, the engines' execution and the facts.
- An assumption is named in the report, and checked on the data before each run.
- For each engine, `str(report)` prints one `evidence:` line: the plan's class on that engine, whether it rests on a proof (`proved by …`) or on tests at a pinned engine version (`tested at 2.0.0`), and the engine facts behind it, which the [ledgers](https://alexandernenninger.github.io/substrait-lean/ledgers/) list with their evidence.

``` text
semantics: portable
evidence: duckdb exact, tested at 2.0.0 (facts duckdb-R6; ...)
evidence: polars exact, proved by ... on polars's model (facts polars-sum-int)
evidence: spark shim, proved by ... on spark's model (facts spark-sum-int, spark-exec-parallel)
```

[Row caps](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/how-to-bounds.md#row-caps) shows such a report in full, with the names of the proofs.


# Running is separate

A report proves; it runs nothing. `report.run(con, engine)` runs the plan it checked: it checks the tables against the schema the plan was proved for (a missing column, a changed type, a NULL in a non-null column, an integer outside its declared width), then the preconditions on the data, refuses a batch that breaks one ([PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError)), chooses a route to the engine and records it in `report.routes`. A report that is not proved is refused there too ([UnverifiedRunError](../reference/errors.UnverifiedRunError.md#sverify.errors.UnverifiedRunError)) unless `unverified=True` says otherwise. `report.to_json()` writes the report for another tool, and `report.to_substrait()` exports the proved plan with its contract.

[Contracts](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/how-to-contracts.md#contracts) shows reports in full, and [the rejection set](../semantics/reference-semantics.md#errors) what a report may refuse.
