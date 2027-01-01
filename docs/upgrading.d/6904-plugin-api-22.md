If you maintain an engine package, build it for plugin interface 22. `PLUGIN_API_OLDEST` is 22 too, so sverify
skips a package built for an older one, with an `EnginePluginWarning`. The engine's manifest is now the only
place for what the engine runs and computes, and the Python record holds only code
([#6904](https://github.com/AlexanderNenninger/sverify/issues/6904)). If you use sverify's own engine packages, update
them with sverify. You don't need to change anything else.

Set `built_for=22`, and move each field that is gone:

| Before | Now |
|---|---|
| `Profile(checker=...)` | `Profile(manifest=...)`, the file that `sverify manifest derive` or your Lean build writes. A package ships no checker. `SVERIFY_CHECKER` still names one |
| `Profile(versions=...)` | `header.versions` in the manifest |
| `Profile(version_range=...)` | `header.version_range` in the manifest |
| `Profile(floor_division=True)` | `FLOOR` as the only behaviour at `division_type`, for `int.div` and `int.mod`, in the manifest's `table` |
| `EnginePlugin(refuses={"reverse": (reason, link)})` | an entry of `functions.refused` in the manifest. `refuses` keeps the pairs of a function and a window frame |

A package that still passes such a field to `Profile` fails to load, and the warning names what replaces it.

Pass the optional fields of `Profile`, `SQLFrontEnd` and `Lifted` by name:

```python
SQLFrontEnd("mydb", lift, assumes="MyDB 3.1")
Lifted(plan, schema, differences=("...",))
```

With positional arguments, `Profile` and `SQLFrontEnd` fail when the package loads. `Lifted` is built by your lift,
so there the `TypeError` comes with the first query it reads. Run your package's tests to find it.

Print or seal the manifest again. Sverify reads schema 2, and refuses a file of schema 1 with both versions
named. For a manifest you wrote by hand, set `header.schema` to 2, write each entry of `functions.refused` as
an object, and run `sverify manifest seal`:

```json
{"name": "reverse", "reason": "MyDB has no REVERSE", "ids": null, "issue": null}
```

`ids` are the facts that show the refusal, and `issue` is the number of sverify's issue that tracks it. Leave
both null for a function that your engine refuses for good. Sverify then says that your package refuses it. You can put
a link to your own tracker in `reason`.

`Runner.refuse_plan` is now always asked. Before, sverify skipped it for an engine with a `Dialect`, and where the
plan didn't give every column's type. It is asked after the dialect, and the first refusal is the one shown. A
plan that ran before is refused if your hook refuses it.

Sverify now refuses a value it doesn't know, such as a setting's `action` other than `refuse` and `warn`, by its name.
It also no longer looks for packages under the entry-point group `sverify.profiles`, which it stopped loading in 0.13.
