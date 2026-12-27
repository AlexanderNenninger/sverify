### An engine's functions and settings come from its checker

- Sverify reads which functions and guards an engine runs, which settings its facts hold under and how it gives the time from the engine's checker or manifest. An engine plugin no longer repeats them in Python ([#5011](https://github.com/AlexanderNenninger/sverify/issues/5011)).
- An engine whose plugin has a profile that the checker in use doesn't know raises `EngineMissingError` when a call names the engine. The message says to install its checker or manifest.
- `sverify.engines.plan.settings_of(engine)` lists the settings.
