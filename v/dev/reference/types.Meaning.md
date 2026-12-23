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


(`verify(semantics="polars")`). The proof under the portable semantics carries over where every option the plan reads is within it on that engine, or is one where the engine's value never matters for this plan ([bases](types.Meaning.md#sverify.types.Meaning.bases)). Under `semantics="polars"` or `"spark"` the report's other verdicts, and every run, rest on the portable route. Under `semantics="duckdb"` this is the report's verdict, the one its native run on DuckDB cites, and the portable route's is shown beside it ([engine profiles](https://github.com/AlexanderNenninger/sverify/blob/main/docs/engine-profiles.md)).


## Parameter Attributes


`semantics: str`  
The engine whose profile the plan's meaning is under.

`verdict: Verdict`  
The verdict under that profile, as [Report.verdict](Report.verdict.md#sverify.Report.verdict) gives the report's: PROVED where every postcondition holds on every result the profile allows; PROVED_WITH_CHECKS where that rests on the issues the report assumes (`Report.assumed`), which the job checks on the data before it uses the result; UNPROVED otherwise (#4949).

`bases: dict[str, str]`  
Each option where the profile allows more than the portable semantics, and why it does not change the verdict: `"unreached: issue"` (the plan raises nowhere there), `"no double"` (only doubles read the option), `"non-empty"` (no group of the aggregate is empty), `"no list"` (only lists and structs read the option), `"nonzero divisor"` (every divisor is a nonzero constant, so no division is by zero) or `"unreached: issue (assumed, checked on the data)"` (the plan raises nowhere there on data that passes the assumed checks, [Verdict.PROVED_WITH_CHECKS](Verdict.md#sverify.Verdict.PROVED_WITH_CHECKS)).

`open: tuple[str, …]`  
The options where the profile allows more and no reason applies: each leaves the postconditions unproved under the profile.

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
