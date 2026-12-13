## types.Meaning


The verdict on the plan's meaning under an engine's own profile


Usage

``` python
types.Meaning(
    profile,
    proved,
    with_checks,
    bases,
    open,
    _any_value=(),
    _any_value_label=""
)
```


(`verify(semantics="polars")`). The proof under the portable semantics carries over where every option the plan reads is within it on that engine, or is one where the engine's value never matters for this plan ([bases](types.Meaning.md#sverify.types.Meaning.bases)). The report's other verdicts, and every run, rest on the portable route ([engine profiles](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/engine-profiles.md)).


## Parameter Attributes


`profile: str`  
The engine whose profile the plan's meaning is under.

`proved: bool`  
Every postcondition holds on every result that profile allows.

`with_checks: bool`  
The proof rests on the issues the report assumes (`Report.assumed`), which the job checks on the data before it uses the result: the verdict is PROVED_WITH_CHECKS, as the portable route's.

`bases: dict[str, str]`  
Each option where the profile allows more than the reference, and why it does not change the verdict: `"unreached: issue"` (the plan raises nowhere there), `"no double"` (only doubles read the option), `"non-empty"` (no group of the aggregate is empty), `"no list"` (only lists and structs read the option) or `"unreached: issue (assumed, checked on the data)"` (the plan raises nowhere there on data that passes the assumed checks, [with_checks](types.Meaning.md#sverify.types.Meaning.with_checks)).

`open: tuple[str, …]`  
The options where the profile allows more and no reason applies: each leaves the postconditions unproved under the profile.

`_any_value: tuple[str, …] = ()`  
The open options whose every call is any value under the profile (ruling 295 W).

`_any_value_label: str = ``""`  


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
