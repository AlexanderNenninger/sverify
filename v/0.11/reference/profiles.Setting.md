## profiles.Setting


A setting a profile assumes. [affects](profiles.Setting.md#sverify.profiles.Setting.affects) and [options](io.Storage.md#sverify.io.Storage.options) are keyword-only,


Usage

``` python
profiles.Setting(
    name,
    expected,
    action,
    *,
    affects="",
    options=(),
)
```


so a call in the old form with the facts fourth raises (#3402).


## Parameter Attributes


`name: str`  

`expected: tuple[Any, …]`  
The values the profile's facts hold under (normalised: lower-case strings, bools).

`action: Literal[``"refuse", `<span class="st">`"warn"``]`</span>  
`"refuse"` where a choice-table row depends on the setting, `"warn"` where only behaviour sverify does not rely on changes.

`affects: str = ``""`  
What it changes, for the message.

`options: tuple[str, …] = ()`  
The choice-table options it changes. A plan that depends on none of them, or states the behaviour at each (`"stated"` in its dependency report, as a sort's NULLS LAST), does not rely on the setting, and the run only warns. Empty: every plan relies on it.
