### Plugin and proposer registries refuse what they can't resolve

Part of [#4502](https://github.com/AlexanderNenninger/sverify/issues/4502).

- `sverify.profiles.plugins()` is read-only. An edit to it raises `TypeError`.
- An engine whose name isn't lower case, or whose runtime is `local` with no
  `run`, is skipped with a `ProfilePluginWarning`.
- A session that two engines recognise raises `PluginConflictError`.
- `Runtime.credentials` defaults to a read-only mapping.
- A proposer entry point that doesn't load, or a name two packages register,
  warns and is left out, and asking for it by name raises
  `PluginConflictError`. The other proposers keep working.
- A rewrite proposer gets copies of the report's request.
- `--sv-engines=","` is a pytest usage error, where it skipped every test.
- A refused `sverify.sql.register` call adds nothing.
