# sverify-dbt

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

Check a dbt project's tests and model contracts with sverify, before the models run.

    import sverify_dbt

    result = sverify_dbt.check("path/to/project")   # after `dbt compile`
    print(result)
    result.write_selectors("path/to/project/selectors.yml")

Each model's compiled SQL is proved with [sverify.verify](../reference/verify.md#sverify.verify) against the tests on the models and sources it reads. A test proved there holds on every run whose inputs pass their tests. An incremental model's proved tests hold for its full refresh, and its incremental runs can still break them, so `dbt build` may skip only `result.skippable`, the tests the selector `sverify_proved` holds (`dbt build --exclude selector:sverify_proved`).


# `__version__`

``` python
__version__: str
```

The version of sverify-dbt, which is sverify's too.


# `CheckResult`

``` python
class CheckResult
```

The result of `check` for a project.


## `CheckResult.project_tests`

``` python
project_tests
```

The tests on no single model (a singular test reading several), listed once for the project: not checked.


## `CheckResult.selected`

``` python
selected
```

Whether the check reported on some models only (`check(select=...)`).


## `CheckResult.dbt_version`

``` python
dbt_version
```

The dbt-core version that compiled the project.


## `CheckResult.suggestions`

``` python
suggestions(self) -> list[Suggestion]
```

The tests sverify suggests adding, so that it proves more: what each model needs ([Report.needs](../reference/Report.needs.md#sverify.Report.needs)), and the tests on the inputs under which an unproved test would hold ([Postcondition.needs](../reference/types.Postcondition.md#sverify.types.Postcondition.needs)). One per relation, column and test.


## `CheckResult.suggestions_yaml`

``` python
suggestions_yaml(self) -> str
```

`suggestions` as a dbt properties file, with each test's reason as a comment: merge it into the project's YAML (dbt rejects a second entry for a relation another file describes).


## `CheckResult.proved_tests`

``` python
proved_tests
```

The tests proved before any model runs. Not all of them may be skipped: an incremental model's incremental runs can still break its proved tests. `skippable` and `write_selectors` hold the ones `dbt build` may skip (#4270).


## `CheckResult.skippable`

``` python
skippable
```

The proved tests `dbt build` may skip ([proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) less those that must run, `TestResult.must_run`).


## `CheckResult.refused_contracts`

``` python
refused_contracts
```

The models with an enforced contract that sverify refused: their contract is not checked, which a gate on contracts must not read as met.


## `CheckResult.unproved_constraints`

``` python
unproved_constraints
```

The constraints that are not proved or, on a model that was read, not checked. A refused model's are not: `refused_contracts` lists it.


## `CheckResult.to_dict`

``` python
to_dict(self, exit_code: int | None = None) -> dict[str, Any]
```

The result as JSON-ready data: the envelope of `sverify check --format json` (`cli.schema.json`), with each model as an item and the dbt project's own keys beside it. `exit_code` is the exit the CLI returns: by default the one `sverify-dbt check` returns, which fails on a contract that does not match, a constraint not proved and an enforced contract left unchecked (#4270).


## `CheckResult.selector`

``` python
selector(self, name: str = 'sverify_proved') -> dict[str, Any]
```

A dbt selector that selects the proved tests, for `dbt build --exclude selector:<name>`.


## `CheckResult.write_selectors`

``` python
write_selectors(self, path: str | Path, name: str = 'sverify_proved') -> Path
```

Add (or replace) the selector [name](../reference/io.Secret.md#sverify.io.Secret.name) in a dbt selectors file, keeping its other selectors. dbt reads `selectors.yml` at the root of the project; then `dbt build --exclude selector:<name>` skips the proved tests.

Raises:

- `ValueError`: The check reported on some models only: its selector would drop the proved tests of the others, so `dbt build` would run them again. Write it from a full check.


# `ContractIssue`

``` python
class ContractIssue
```

Where the model's result and its contract disagree.


# `ModelResult`

``` python
class ModelResult
```

Everything `check` found about one model.


## `ModelResult.refused`

``` python
refused
```

Why the model was not checked at all: the first of `blockers`.


## `ModelResult.blockers`

``` python
blockers
```

Each reason found why sverify does not read the model. A refusal of a join or of another part that is no expression ends the search, so there may be more.


## `ModelResult.cause`

``` python
cause
```

The unique id of the refused model this one's refusal comes from, through any number of models between them; None where the reason is the model's own.


## `ModelResult.enforced`

``` python
enforced
```

Whether the model has an enforced contract.


## `ModelResult.constraints`

``` python
constraints
```

The contract's constraints, when the contract is enforced.


## `ModelResult.contract`

``` python
contract
```

The contract's mismatches (empty: it matches); None without an enforced contract.


## `ModelResult.may_fail`

``` python
may_fail
```

Runtime errors sverify could not rule out.


## `ModelResult.assumed`

``` python
assumed
```

The `SUM`s assumed to fit their type and the double operations assumed to stay finite. dbt checks neither, and the engine may give a value there: DuckDB's integer `SUM` returns a `HUGEINT` (`duckdb-R6`). So the model's proved tests run (`TestResult.must_run`), with a note that names the assumption.


## `ModelResult.deterministic`

``` python
deterministic
```

Two runs on dbt's engine give the same result up to row order, as far as sverify proves it: no rows tie in an `ORDER BY` that picks among them, and the engine's own profile leaves no option of the model open (`Report.meaning`). A sum of doubles leaves the order of its additions open. False too where the report has no verdict under that profile.


## `ModelResult.not_assumed`

``` python
not_assumed
```

Tests on the inputs left out of the preconditions, and why.


## `ModelResult.sql`

``` python
sql
```

The compiled SQL as checked: each input read by its table name.


## `ModelResult.types`

``` python
types
```

The column types of the compiled SQL, as its engine names them.


# `NeededTest`

``` python
class NeededTest
```

A test an input needs before sverify can prove anything of the model: a precondition sverify inferred ([Report.needs](../reference/Report.needs.md#sverify.Report.needs)).


## `NeededTest.on`

``` python
on
```

The input, as `source('app', 'orders')` or `ref('stg_orders')`.


## `NeededTest.test`

``` python
test
```

The test to add, as YAML: `dbt_utils.accepted_range: {...}`.


## `NeededTest.why`

``` python
why
```

The runtime error it rules out, and where, in words.


## `NeededTest.condition`

``` python
condition
```

The condition, as SQL.


# `Project`

``` python
class Project
```

The parts of a compiled dbt project the check reads.


## `Project.hooks`

``` python
hooks
```

The non-empty hooks of every node, whatever its kind or package, but an `operation`: that is an `on-run-start` or `on-run-end` hook itself, and dbt runs no hook of its config. The Python models are here too.


## `Project.run_hooks`

``` python
run_hooks
```

The `on-run-start` and `on-run-end` hooks, one operation each.


## `Project.materializations`

``` python
materializations
```

The materializations a project or an installed package overrides, each with the unique id of its macro ([view](../reference/engines.parts.PartsState.md#sverify.engines.parts.PartsState.view): `macro.proj.materialization_view_duckdb`): dbt builds a model so with that macro, not its own. `seed` is also there where one overrides a macro that makes a seed's table.


## `Project.models`

``` python
models
```

The models, upstream first (a topological order of `depends_on`).


## `Project.tests_on`

``` python
tests_on(self, uid: str | None) -> list[Test]
```

The tests on relation `uid`; with None, those on no single one.


## `Project.tests_by_relation`

``` python
tests_by_relation(self) -> dict[str | None, list[Test]]
```

The tests by the relation they are on, as `tests` holds them now. A check reads it once, since every model asks for its own tests and its inputs'; a cached index would go stale when a caller edits `tests` (#4530).


# `ProjectError`

``` python
class ProjectError(Exception)
```

The project cannot be read: no manifest, or an adapter no installed sverify profile reads.


# `TestResult`

``` python
class TestResult
```

One of a model's tests or contract constraints.


## `TestResult.test`

``` python
test
```

The test's unique id; None for a constraint.


## `TestResult.name`

``` python
name
```

The test node's name, as selectors know it; None for a constraint.


## `TestResult.label`

``` python
label
```

`not_null(order_id)`, `primary_key(customer_id)`.


## `TestResult.kind`

``` python
kind
```

`"test"` or `"constraint"`.


## `TestResult.status`

``` python
status
```

`"proved"`, `"not_proved"` or `"not_checked"` (`"pending"` while the check runs).


## `TestResult.why`

``` python
why
```

Why it is not proved or not checked.


## `TestResult.counterexample`

``` python
counterexample
```

Inputs meeting every test upstream on which the model breaks it.


## `TestResult.must_run`

``` python
must_run
```

Whether `dbt build` must run the test though it is proved: True for a test of a model whose built table is not its SELECT's rows alone (an incremental model, or another materialization than a table or view), for every test of a model that reads such a table, directly or through others, whose columns may have older types, for every test of a project with a pre-hook or post-hook, for a test proved from tests that dbt may not run before it (an unordered upstream), for a test whose proof assumes something that dbt does not check (`ModelResult.assumed`), and for a test that stores its failures (`store_failures`), which a skip would leave as the last run wrote them.


## `TestResult.would_hold`

``` python
would_hold
```

Tests on the inputs under which it would be proved: per input, the column and the test's YAML.


## `TestResult.reason`

``` python
reason
```

sverify's code for why the condition is not proved (`may_be_false`, `not_a_key`, …): the one `sverify explain` takes; [why](../reference/types.Route.md#sverify.types.Route.why) is the prose. For a test not checked because it is on the model as a whole, the code of its kind in [sverify.DATASET_KINDS](../reference/DATASET_KINDS.md#sverify.DATASET_KINDS) (`aggregate_statistic`, …), on which a tool leaves the test to dbt.


## `TestResult.skippable`

``` python
skippable
```

Whether `dbt build` may skip the test: it is proved, and nothing blocks it.


# `check`

``` python
check
```

Check a compiled dbt project with sverify: each model's tests and contract, proved from the tests on what it reads.

Each model is checked on its own, as dbt builds it: its compiled SQL is `sv.verify`'s transformation over its inputs (its [ref](../reference/io.Secret.md#sverify.io.Secret.ref)s and [source](../reference/io.Sink.md#sverify.io.Sink.source)s), the tests on those inputs are [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), and its own tests and contract constraints are `ensures`. Under `dbt build` a failing test with severity error skips every model downstream, so a model's inputs meet their tests whenever it runs: they are its preconditions, proved or not.


# `load`

``` python
load(project: str | Path, target_path: str | Path = 'target') -> Project
```

Read `<project>/<target_path>/manifest.json` (and `catalog.json`).

Raises:

- `ProjectError`: There is no manifest (run `dbt compile` first), or no installed sverify profile reads the project's adapter (`sverify_dbt.adapters`).
