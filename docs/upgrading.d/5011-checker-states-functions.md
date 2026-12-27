If you maintain an engine plugin, remove these fields from its record. Sverify
reads each from the engine's checker or manifest, where the plugin's Lean entry
states it:

| Removed | Where the Lean entry states it |
|---|---|
| `EnginePlugin.functions` | `EngineProfile.functions.extra` |
| `EnginePlugin.window_functions` | `EngineProfile.functions.window` |
| `EnginePlugin.guards` | `EngineProfile.functions.guards` |
| `Profile.settings` | `EngineProfile.settings` |
| `Profile.context_fact` | `EngineProfile.context`, `perStatement` |
| `Profile.context_refused` | `EngineProfile.context`, `refused` |

The packages `sverify_duckdb`, `sverify_polars`, `sverify_spark` and
`sverify_snowflake` no longer export `SETTINGS`. Read an engine's settings with
`sverify.engines.plan.settings_of("<engine>")`.

Ship the checker or manifest with a record that has a `profile`. Where the
checker in use doesn't know the profile, a call that needs one of these facts
raises `sverify.errors.EngineMissingError`
([#5011](https://github.com/AlexanderNenninger/sverify/issues/5011)).

`verify(semantics="<engine>")` raises the same error, an `ImportError`, where the
checker in use has no such profile. It raised a `ValueError` before, so an
`except ValueError` around the call no longer catches it:

```python
# skip: needs an engine package without its checker
from sverify.errors import EngineMissingError

try:
    report = sv.verify(expr, semantics="snowflake")
except EngineMissingError as e:
    print(e)
```
