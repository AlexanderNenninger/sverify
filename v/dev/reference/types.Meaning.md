## types.Meaning


The verdict on the plan's meaning under an engine's own profile


Usage

``` python
types.Meaning(
    semantics,
    verdict,
    bases,
    open,
    _any_value=(),
    _any_value_label="",
    _portable=None
)
```


(`verify(semantics="polars")`). The proof under the portable semantics carries over where every option the plan reads is within it on that engine, or is one where the engine's value never matters for this plan ([bases](types.Meaning.md#sverify.types.Meaning.bases)). So [verdict](Report.verdict.md#sverify.Report.verdict) says whether the whole plan means under the engine what it means under the portable semantics, and one option without a reason ([open](types.Meaning.md#sverify.types.Meaning.open)) makes it UNPROVED, also where every postcondition keeps its proof. No run cites it: under `semantics="polars"` or `"spark"` every run rests on the portable route, and under `semantics="duckdb"` a native run cites [Report.verdict](Report.verdict.md#sverify.Report.verdict), which judges each postcondition under DuckDB's profile by the options that reach it. A rank by a sum of doubles, with no postcondition, is proved there and UNPROVED here ([engine profiles](https://github.com/AlexanderNenninger/sverify/blob/main/docs/engine-profiles.md)).


## Parameter Attributes


`semantics: str`  
The engine whose profile the plan's meaning is under.

`verdict: Verdict`  
The verdict under that profile: PROVED where no option is [open](types.Meaning.md#sverify.types.Meaning.open) and every postcondition holds on every result the profile allows; PROVED_WITH_CHECKS where that rests on the issues the report assumes (`Report.assumed`), which the job checks on the data before it uses the result; UNPROVED otherwise (#4949).

`bases: dict[str, str]`  
Each option where the profile allows more than the portable semantics, and why it does not change the verdict: `"unreached: issue"` (the plan raises nowhere there), `"no double"` (only doubles read the option), `"non-empty"` (no group of the aggregate is empty), `"no list"` (only lists and structs read the option), `"nonzero divisor"` (every division where the profile allows more has a nonzero constant as its divisor) or `"unreached: issue (assumed, checked on the data)"` (the plan raises nowhere there on data that passes the assumed checks, [Verdict.PROVED_WITH_CHECKS](Verdict.md#sverify.Verdict.PROVED_WITH_CHECKS)).

`open: tuple[str, …]`  
The options where the profile allows more and no reason applies: each leaves the postconditions it can reach unproved under the profile.

`_any_value: tuple[str, …] = ()`  
The open options whose every call is any value under the profile (ruling 295 W).

`_any_value_label: str = ``""`  

`_portable: bool | None = None`  
The portable profile's verdict, where the report's verdict is this one (`semantics="duckdb"`, ruling 375 S1): shown beside it, read by nothing that runs. None where the report's verdict is the portable profile's.


## Methods

| Name | Description |
|----|----|
| [line()](#line) | The verdict in one line, beside the portable route's ([portable](types.Postcondition.md#sverify.types.Postcondition.portable)). |

------------------------------------------------------------------------


#### line()


The verdict in one line, beside the portable route's ([portable](types.Postcondition.md#sverify.types.Postcondition.portable)).


Usage

``` python
line(portable)
```
