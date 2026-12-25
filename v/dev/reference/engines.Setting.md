## engines.Setting


An engine setting a profile assumes ([Profile.settings](engines.Profile.md#sverify.engines.Profile.settings)). Before a


Usage

``` python
engines.Setting(
    name,
    expected,
    action,
    *,
    affects="",
    options=(),
)
```


routed run, sverify reads the setting in the run's session ([Runner.read_settings](engines.Runner.md#sverify.engines.Runner.read_settings)) and refuses or warns where its value is not one of [expected](engines.Setting.md#sverify.engines.Setting.expected): it refuses where [action](engines.Setting.md#sverify.engines.Setting.action) is `"refuse"`, and warns where it is `"warn"` or the plan relies on none of [options](io.Storage.md#sverify.io.Storage.options). State one for each setting that changes a value the profile's facts state. [affects](engines.Setting.md#sverify.engines.Setting.affects) and [options](io.Storage.md#sverify.io.Storage.options) are keyword-only.


## Parameter Attributes


`name: str`  
The setting's name, as the engine's session reads it (`default_null_order`).

`expected: tuple[Any, …]`  
The values the profile's facts hold under (normalised: lower-case strings, bools).

`action: Literal[``"refuse", `<span class="st">`"warn"``]`</span>  
`"refuse"` where a choice-table row depends on the setting, `"warn"` where only behaviour sverify does not rely on changes.

`affects: str = ``""`  
What it changes, for the message.

`options: tuple[str, …] = ()`  
The choice-table options it changes. A plan that depends on none of them, or states the behaviour at each (`"stated"` in its dependency report, as a sort's NULLS LAST), does not rely on the setting, and the run only warns. Empty: every plan relies on it.
