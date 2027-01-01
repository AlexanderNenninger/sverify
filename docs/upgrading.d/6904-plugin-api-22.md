If you maintain an engine package, build it for plugin interface 22. `PLUGIN_API_OLDEST` is 22 too, so sverify
skips a package built for an older one, with an `EnginePluginWarning`. The engine's manifest now states its
versions, its functions and its choices, and the Python record no longer repeats them
([#6904](https://github.com/AlexanderNenninger/sverify/issues/6904)). If you use sverify's own engine packages, update
them with sverify.

`sverify-snowflake` no longer has a checker of its own, so `sverify_snowflake.checker()` is gone and sverify ignores
`$SVERIFY_SNOWFLAKE_CHECKER`. If you set that variable to run another build of the checker, set `SVERIFY_CHECKER`
instead. Nothing else changes for you.

Set `built_for=22`, and move each field that is gone:

| Before | Now |
|---|---|
| `Profile(checker=...)` | `Profile(manifest=...)`, the file that `sverify manifest derive` or your Lean build writes. Sverify's own checker loads it. To run another build of the checker, set `SVERIFY_CHECKER` |
| `Profile(versions=...)` | `header.versions` in the manifest |
| `Profile(version_range=...)` | `header.version_range` in the manifest |
| `Profile(floor_division=True)` | two entries of `table.choices` in the manifest, shown below |
| `EnginePlugin(refuses={"reverse": (reason, link)})` | an entry of `functions.refused` in the manifest. `refuses` keeps the pairs of a function and a window frame |

A package that still passes such a field to `Profile` fails to load, and the warning names what replaces it.

For an engine whose integer division rounds down, `table.choices` holds:

```json
["int.div", ["division_type", {"oneOf": {"bs": ["FLOOR"]}}]],
["int.mod", ["division_type", {"oneOf": {"bs": ["FLOOR"]}}]]
```

`table` goes with `rows`, `profile` and `settings`
([A manifest written by hand](engine-profiles.md#a-manifest-written-by-hand)).

Pass the optional fields of `Profile`, `SQLFrontEnd` and `Lifted` by name:

```python
SQLFrontEnd("mydb", lift, assumes="MyDB 3.1")
Lifted(plan, schema, typed_lists=frozenset({"tags"}))
```

With positional arguments, `Profile` and `SQLFrontEnd` fail when the package loads. `Lifted` is built by your lift,
so there the `TypeError` comes with the first query it reads. Run your package's tests to find it.

Write the manifest again: run `sverify manifest derive`, print it from your Lean build, or seal the one you wrote
by hand. Sverify reads schema 2, and refuses a file of schema 1 with both versions
named. For a manifest you wrote by hand, set `header.schema` to 2, write each entry of `functions.refused` as
an object, and run `sverify manifest seal`:

```json
{"name": "reverse", "reason": "MyDB has no REVERSE", "ids": null, "issue": null}
```

`ids` are the facts that show the refusal, and `issue` is the number of sverify's issue that tracks it. Leave
both null for a function that your engine refuses for good. Sverify then says that your package refuses it. You can put
a link to your own tracker in `reason`.

Every route now asks `Runner.refuse_plan`, also for an engine with a `Dialect`, where it is asked after the dialect.
The first refusal is the one shown. Where the plan doesn't give every column's type, sverify used to skip the hook.
Now the route asks it with the types the plan was verified for, and the run asks again with the types of its own tables,
before the engine runs the plan. In a refresh of several nodes, earlier nodes may be written by then. The error names
them. A plan that ran before is refused if your hook refuses it.

Sverify now refuses a value it doesn't know: a setting's `action`, for example, is `refuse` or `warn`.
[Stability](stability.md) lists these values. For a manifest, the error names the field that holds the value.
Sverify also no longer looks for packages under the entry-point group `sverify.profiles`, which it stopped loading in 0.13.
