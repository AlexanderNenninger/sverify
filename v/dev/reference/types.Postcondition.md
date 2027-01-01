## types.Postcondition


One postcondition in a [Report](Report.md#sverify.Report), and what became of its proof.


Usage

``` python
types.Postcondition(
    label,
    proved,
    value,
    counterexample=None,
    checked=False,
    needs=(),
    ignores=(),
    reads=None,
    robust=False,
    _checker_ignores=None,
    robust_on=(),
    allowed=False,
    without_assumed=False,
    meaning=None,
    depends=None,
    approx=False,
    nullable=None,
    condition=None,
    _inferred_used=False,
    _open_measure=None,
    detail=None,
    hash_of=None,
    _profile_open=(),
    _profile_why=None,
    _raises=(),
    ties=False
)
```


Frozen: a transform's cached report serves every call (#4502 Z2).


## Parameter Attributes


`label: str`  
The condition as written, e.g. "(\_.amount \>= 0)" or "unique(id)".

`proved: bool`  
Whether the checker proved it.

`value: str`  
What the checker established about the condition, e.g. "TRUE or NULL".

`counterexample: Counterexample | None = None`  
For an unproved condition: inputs meeting the preconditions on which it fails, if the search (`sverify.counterexample`) found one.

`checked: bool = ``False`  
For an unproved condition with `on_unproved="check"`: it is checked on the output data instead, on a bound result when it is built, or on a node at every refresh before its sink commits.

`needs: tuple[Needed, …] = ()`  
For an unproved condition, the preconditions on the inputs that [requires](ContractedTransform.md#sverify.ContractedTransform.requires) does not state and under which the checker proves it, one [Needed](types.Needed.md#sverify.types.Needed) each: those its proof used where sverify inferred them ([reason](types.Postcondition.md#sverify.types.Postcondition.reason) is `"needs"`, under `verify(on_inferred="error")`), or those the checker suggests (`_.x * 2 <= 100` holds with `_.x <= 50`). The set is sufficient, not claimed minimal: where the proof used inferred preconditions it lists every inferred bound of the report, not only those this condition's proof used. Never assumed: adding them is the author's choice ([Report.suggested_requires](Report.suggested_requires.md#sverify.Report.suggested_requires) adds the inferred ones).

`ignores: tuple[str, …] = ()`  
The components of the observation (`sv.equivalent`) the condition depends on but the observation ignores (D12, \#444): the proof under the portable semantics does not carry to an engine whose result is only equal up to the observation. Empty for a condition the observation keeps.

`reads: tuple[str, …] | None = None`  
The output columns the condition reads; None where that is not known (every column).

`robust: bool = ``False`  
Proved on every value an engine's doubles may take: each double column the condition reads widened by its bound (the bound the report's `lenses:` line prints) and, for a sum, an average or a variance, kept to its sign (`EngineRobust.robust`, \#1045). Such a condition needs no `sv.approx`.

`_checker_ignores: tuple[str, …] | None = None`  
What the checker reports the condition ignores (#1071), the same components as [ignores](types.Postcondition.md#sverify.types.Postcondition.ignores), decided in Lean: None where the checker does not report them (a table condition, or a plan shape `Expr.depends` does not read).

`robust_on: tuple[str, …] = ()`  
The engines where [robust](types.Postcondition.md#sverify.types.Postcondition.robust) is a theorem: their sums keep the sign (`FloatBounds.StdModel.TreeSum.sign`). On the others it rests on the engine's facts, and a route there is tested.

`allowed: bool = ``False`  
Proved on every result the portable semantics allows, whichever values the plan's open measures take (`QUANTILE_CONT`, a black box). The checker's proofs cover them all (`check_proved_allowed`, `check_keys_sound_allowed`), so it equals [proved](types.Postcondition.md#sverify.types.Postcondition.proved); an answer that does not say so leaves it false, and the condition then fails closed (`open_measure`).

`without_assumed: bool = ``False`  
Proved without the report's assumed issues (`Report.assumed`): it holds whatever happens there, as a key does beside a sum of doubles that may overflow. Read it only together with [proved](types.Postcondition.md#sverify.types.Postcondition.proved); the condition still needs the report's preconditions. The checker says so under an engine's own semantics alone (`semantics="duckdb"`), for a condition on the rows or a key. It may be False where nothing is assumed, so ask `not report.assumed or p.without_assumed`.

`meaning: ConditionMeaning | None = None`  
The verdict on this condition under the engine's own profile, where the report has one (`Report.meaning`). None without one, and for a condition on the table other than [unique](unique.md#sverify.unique).

`depends: tuple[str, …] | None = None`  
The components of an observation the condition's value depends on, as the checker computes them from the columns it reads (`Expr.depends`, `core/Sverify/Core/Robust.lean`): an observation that coarsens none of them keeps the condition TRUE (`Expr.robust_of_depends`). None where the checker does not know them.

`approx: bool = ``False`  
The condition is `sv.approx(...)`: it allows for rounding.

`nullable: tuple[str, …] | None = None`  
Of the columns it reads, those the report says may be NULL; None where that is not known.

`condition: Any = None`  
The condition as it was given in `ensures` (a SQL string, an Ibis expression, `unique(...)`, …), to pair the result with it; None for a report not built by [verify](verify.md#sverify.verify) or a transform.

`_inferred_used: bool = ``False`  
Proved only with the preconditions sverify inferred: the stated ones alone do not prove it ([verify](verify.md#sverify.verify) sets [needs](Report.needs.md#sverify.Report.needs) from it, \#701).

`_open_measure: str | None = None`  
Proved on the orders of the rows, where the plan has an open measure and the condition is not [allowed](types.Postcondition.md#sverify.types.Postcondition.allowed) (ruling 377): why, one clause per measure, as "`quantile_cont(x)` may give another double between the two neighbours, and the proof covers one". The verdict covers every result the portable semantics allows (`verdict_proved_sound`), and this proof covers the orders only, so it is not proved.

`detail: str | None = None`  
Why it is not proved, in the user's terms, where the report found more than the checker's value says (`_key_reasons`, `_null_reasons`, \#688): [why](types.Route.md#sverify.types.Route.why) reads it first.

`hash_of: tuple[str, …] | None = None`  
For an unproved [unique](unique.md#sverify.unique) of one column that is a hash (`md5`, `sha256`), which no key of the columns it is computed from makes unique: those columns' names in the result, and `()` where the result leaves one of them out. A [unique](unique.md#sverify.unique) of them may be proved, and does not replace this one: two rows that differ there can still have one hash. None for any other condition.

`_profile_open: tuple[str, …] = ()`  
Proved under the portable semantics, and not under the engine's own profile the report's verdict is under (`semantics="duckdb"`, ruling 375): the options that profile leaves open with no basis.

`_profile_why: str | None = None`  
With `_profile_open`, why in words: the options the profile pins to a value other than the portable profile's, which the proof does not cover yet, and those it leaves open (#3175).

`_raises: tuple[str, …] = ()`  
Unproved because evaluating the condition itself may raise on a row the preconditions allow, as "overflow in `(x + 1)`" (#4469): a proved postcondition is TRUE and raises on no row.

`ties: bool = ``False`  
Unproved only because rows may tie: the checker proves it where every window orders its rows totally (`Report.ties` names where they may not). The counterexample search is skipped for it (#691).


## Attributes

| Name | Description |
|----|----|
| [message](#message) | The condition's status in words, as `str(report)` prints it after |
| [portable](#portable) | Proved, and independent of what the observation ignores. |
| [reason](#reason) | Why it is not proved, as a code a tool can act on; None when it |
| [why](#why) | Why it does not hold, in words: what the checker found the condition |

------------------------------------------------------------------------


#### message


The condition's status in words, as `str(report)` prints it after


`message: str`


"ensures :": "proved", or "NOT proved:" and [why](types.Route.md#sverify.types.Route.why); then what the observation ignores that it depends on, and whether it is checked on the output data.


------------------------------------------------------------------------


#### portable


Proved, and independent of what the observation ignores.


`portable: bool`


------------------------------------------------------------------------


#### reason


Why it is not proved, as a code a tool can act on; None when it


`reason: UnprovedReason | None`


is proved and independent of the observation ([portable](types.Postcondition.md#sverify.types.Postcondition.portable)). [why](types.Route.md#sverify.types.Route.why) says the same in words.

- `"lenses"`: proved, but it depends on what the lenses (`sv.equivalent`) ignores.
- `"needs"`: proved only with the preconditions sverify inferred, which [requires](ContractedTransform.md#sverify.ContractedTransform.requires) does not state ([needs](Report.needs.md#sverify.Report.needs) lists them).
- `"not_a_key"`: a [unique](unique.md#sverify.unique) the preconditions do not make a key.
- `"open_measure"`: proved on every order of the rows, but an aggregate's result is open (`QUANTILE_CONT` interpolates between two neighbours) and the proof does not cover every value it allows.
- `"ties"`: rows may tie in an ORDER BY, so the result is not determined.
- `"always_false"`: it is FALSE on every row.
- `"may_be_false"`: it may be FALSE on some rows (and maybe NULL).
- `"may_be_null"`: it may be NULL on some rows, and is never FALSE.
- `"may_raise"`: evaluating it may raise on a row the preconditions allow (an overflow, a division by zero), so it is no value there.
- `"not_proved_kind"`: a condition sverify checks on data only ([references](references.md#sverify.references), [rows_per](rows_per.md#sverify.rows_per), [arrives_within](arrives_within.md#sverify.arrives_within)).
- `"profile_open"`: it holds under the portable semantics, and the engine's own profile the verdict is under (`semantics="duckdb"`) sets an option the plan reads to another value than the portable profile's, or allows other values there, and the proof does not cover that yet.
- `"unknown"`: Lean knows nothing that decides it.


------------------------------------------------------------------------


#### why


Why it does not hold, in words: what the checker found the condition


`why: str`


may be on a row that meets the preconditions, and, where it may be NULL, how to rule that out; for one proved that rests on what the lenses ignore, what that is (#4936).
