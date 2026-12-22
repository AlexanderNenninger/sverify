### A plugin's names are checked at the engine's first use

- The functions, window functions, refusals, guards, SQL dialect and setting options an engine plugin's record names are checked where the engine is first used. A name sverify doesn't know raises `PluginConflictError`, naming it; before, a misspelt name never matched ([#5002](https://github.com/AlexanderNenninger/sverify/issues/5002)).
- An entry point whose name is not its record's engine warns and is skipped.
