### `EnginePlugin`, registered under `sverify.engines`

- An engine package's record is `sverify.engines.EnginePlugin`, formerly `sverify.profiles.ProfilePlugin`, and its warning is `EnginePluginWarning`. The record takes its fields by keyword only. Its parts (`Profile`, `Runner`, `Store`, `SQLFrontEnd`, `Setting`) are imported from `sverify.engines` too, and the module `sverify.profiles` is gone ([#5004](https://github.com/AlexanderNenninger/sverify/issues/5004)).
- Sverify finds engines in the entry-point group `sverify.engines`, formerly `sverify.profiles`. A package registered only under the old group is skipped with a warning that names it, and a call that names its engine raises `EngineMissingError`, which says why.
- The checker's protocol is 27, where it was 10. Rebuild an engine package's checker against this release's Lean sources.
