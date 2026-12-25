### A manifest is checked as it will be when it is loaded

`substrait-check --check-manifest` runs every check an engine's manifest must pass to be loaded, and
refuses it as `<key>: <reason>`: an option, group, behaviour or function sverify doesn't know, a
theorem neither the manifest nor sverify lists, a manifest with proofs printed by another sverify, and
tables that `#check_engine_profiles` would refuse. A plan that reads an option the engine's profile
leaves out is refused on that engine, with the option's name
([#5011](https://github.com/AlexanderNenninger/sverify/issues/5011)).
