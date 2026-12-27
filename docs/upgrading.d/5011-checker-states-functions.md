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

Give the record a `profile` only where its checker or manifest is there. With a
profile that the checker in use doesn't know, a call that names the engine
raises `sverify.errors.EngineMissingError`
([#5011](https://github.com/AlexanderNenninger/sverify/issues/5011)).
