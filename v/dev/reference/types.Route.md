## types.Route


How a plan reaches an engine (`choose`), or why it does not.


Usage

``` python
types.Route(
    engine,
    taken,
    semantics,
    why,
    deterministic=True,
    warnings=(),
    failures=(),
    cls=None,
    evidence=None,
    shims=(),
    shim_texts=(),
    reproducible=None,
    rerun_evidence=None,
    read_routes=dict(),
    fallbacks=(),
    lenses=None,
    bound_proved=None,
    suggested=dict(),
    engine_facts=(),
    theorems=(),
    exact_run=(),
    probed_version=None,
    unprobed_version=None,
    issues=(),
    theorem_facts=(),
    settings=(),
    kept_checks=()
)
```


## Parameter Attributes


`engine: str`  
The engine, by name.

`taken: Taken | None`  
The route taken; `"unverified"` for a plan that is not proved, run with `unverified=True`; None when the plan is refused.

`semantics: str`  
The profile the run is evaluated under: the engine's own for `"native"` and `"transfer"`, `"portable"` for `"translated"`; for a refusal, the profile the plan was verified under. A transfer's proof is under the profile it transfers from, the plan's own [semantics](io.Stored.md#sverify.io.Stored.semantics).

`why: str`  
Why this route, or why none, in words: [Postcondition.reason](types.Postcondition.md#sverify.types.Postcondition.reason) is a code, [why](types.Route.md#sverify.types.Route.why) is words.

`deterministic: bool = ``True`  
Whether the plan's result is determined up to row order (`Report.deterministic`).

`warnings: tuple[str, …] = ()`  
What the run should know: a setting that differs, an open choice in the output.

`failures: tuple[dict, …] = ()`  
For a failed transfer check: the options where the engine's choices are not within the profile's, as `{"group", "option", "from", "to", "facts"}`.

`cls: Class | None = None`  
The plan's class on the engine ("Classes of an engine's functions" in `docs/core-semantics.md`): `"exact"`, `"observed"` (equal to a result the portable semantics allows up to `observation`), `"shim"`, or `"refused"` for a refusal; the worst over the options the proof depends on; `"exact"` where the tables give no class for those options. On a `"native"` or `"transfer"` route `"exact"` says that the proof covers every outcome of the engine; doubles an aggregate adds up are still only within the engine's bound. None only for a run with `unverified=True`, which no proof reaches.

`evidence: Evidence | None = None`  
How well the engine's result is known to agree with the one the plan was verified on: `"proved"` where the agreement follows from what the engine's profile states, else `"tested"`, with the reason in [why](types.Route.md#sverify.types.Route.why). The profile, which rests on recorded and measured facts, is taken as given, and sverify's own translation as correct (`docs/trusted-base.md`, "What a proved engine run covers"). It says nothing of the plan's guarantees: [Report.verdict](Report.verdict.md#sverify.Report.verdict) does. None where no class applies (a refusal, an unverified run), and for a `"native"` or `"transfer"` route, which records none; but a native route is `"tested"` where a function with a domain, such as `sqrt`, reads a double the engine rounds, and no theorem says that its argument stays inside.

`shims: tuple[str, …] = ()`  
The shims the translation writes for this plan, by option.

`shim_texts: tuple[str, …] = ()`  
What each of [shims](types.Route.md#sverify.types.Route.shims) does, as the checker's verdict says it (the `ObsRow` of its option in Lean's engine tables).

`reproducible: Lenses | None = None`  
What a rerun had to reproduce, where the caller required one; the route was refused unless the engine's run-to-run variation refines it.

`rerun_evidence: Evidence | None = None`  
`"proved"` where the tables state every option's run-to-run variation, on recorded facts or a theorem, `"tested"` where a bound the rerun must meet has no theorem; None without [reproducible](types.Route.md#sverify.types.Route.reproducible). An option without a statement refuses the route (`rerun_unknown`).

`read_routes: dict[str, tuple[ReadRoute, str]] = dict()`  
How the engine reads each input table, by name: its `ReadRoute` and why, recorded by [Report.run](Report.run.md#sverify.Report.run) (F53, N11). A table read through Arrow says why it leaves the engine's own reader; a refused one, what refuses it.

`fallbacks: tuple[str, …] = ()`  
On Polars, the nodes of the plan's streaming plan that run on the in-memory engine (`sverify_polars.engine.fallback_nodes`), recorded by [Report.run](Report.run.md#sverify.Report.run): the in-memory engine's facts hold for those.

`lenses: Lenses | None = None`  
The observation up to which the engine's result equals one the portable semantics allows, the coarsest over the options the proof depends on (rows as a multiset, a tolerance on doubles from the plan's bound, …). Set for an `"observed"` route, and for a `"shim"` route where another option leaves such a difference; None where no option does.

`bound_proved: bool | None = None`  
Whether the tolerance in `observation` rests on a bound Lean proves (`Report._epsilon`); False where it rests on a test; None without one.

`suggested: dict[str, list[str]] = dict()`  
For a refusal, what to declare to make the plan verify, as condition labels per input table: an `sv.unique(...)` that determines a result with ties, an `sv.max_rows(n)` under which the plan's bound meets a tolerance.

`engine_facts: tuple[str, …] = ()`  
The engine facts behind the choices the class rests on (`engines/<engine>/facts/`).

`theorems: tuple[str, …] = ()`  
The Lean theorems that prove those choices, where they are proved.

`exact_run: tuple[str, …] = ()`  
The theorems that cover this run end to end, for a plan on the engine's exact route (`with_exact_run`); also among [theorems](types.Route.md#sverify.types.Route.theorems).

`probed_version: str | None = None`  
The engine version the facts were probed at.

`unprobed_version: str | None = None`  
The engine version the run is on where it is in the profile's range but not probed (D70): the proof stands, and the engine step assumes this version computes what the probed one does. None on a probed version.

`issues: tuple[int, …] = ()`  
The issues that track the choices a route is tested for.

`theorem_facts: tuple[str, …] = ()`  
The facts that say what the engine does, which a proof takes as given.

`settings: tuple[tuple[str, Any], …] = ()`  
The engine settings the route was checked under, by name, as read from the session the run uses (`check_settings`): the settings its profile's facts assume. Empty where the engine has none to read, and on Spark before sverify's own session starts, which is read back when it does (`sverify_spark.engine.check_pinned`).

`kept_checks: tuple[str, …] = ()`  
The checks the run may stop on at a limit of the engine, where the portable semantics has a value, each by its kind, its operation and what it needs of the data ("overflow to infinity (avg): every partial sum of a group stays within the largest double"). The verdict stands (#5230, \#6141, rulings 521 T1 and 578).


## Attributes

| Name | Description |
|----|----|
| [refused](#refused) | Whether no route takes the plan to the engine ([kind](types.Issue.md#sverify.types.Issue.kind) is None). |

------------------------------------------------------------------------


#### refused


Whether no route takes the plan to the engine ([kind](types.Issue.md#sverify.types.Issue.kind) is None).


`refused: bool`


## Methods

| Name | Description |
|----|----|
| [__str__()](#__str__) | The class first, then what it means for this plan and the |
| [read_lines()](#read_lines) | Each input table's read route, one line each: "t: native (…)". |

------------------------------------------------------------------------


#### \_\_str\_\_()


The class first, then what it means for this plan and the


Usage

``` python
__str__()
```


evidence: "shim (integer division …); evidence tested". The long form is [reason](types.Postcondition.md#sverify.types.Postcondition.reason).


------------------------------------------------------------------------


#### read_lines()


Each input table's read route, one line each: "t: native (…)".


Usage

``` python
read_lines()
```
