### An engine plugin can name a manifest instead of a checker

- `sverify.engines.Profile.manifest` names an engine's manifest file, and sverify's own checker loads it at the engine's first use ([#5012](https://github.com/AlexanderNenninger/sverify/issues/5012)). A package then needs no checker of its own, and several such engines work side by side.
- Where the checker refuses a manifest, any use of its engine raises `PluginConflictError` with the reason. The other engines keep working.
