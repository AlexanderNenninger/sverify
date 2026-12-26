If you maintain an engine plugin, its record is `EnginePlugin`, imported from
`sverify.engines`, where it was `ProfilePlugin` from `sverify.profiles`. The
module `sverify.profiles` is gone, and no alias stays. This change came without
a release of notice, before the plugin interface's
[one release of notice](stability.md#the-python-api) holds. Before:

```python
from sverify.profiles import WEIGHT, ProfilePlugin, SQLFrontEnd

PLUGIN = ProfilePlugin("toysql", built_for=19, sql=SQLFrontEnd("toysql", lift_toysql))
```

After, with every field by keyword:

```python
from sverify.engines import EnginePlugin, SQLFrontEnd
from sverify.engines.parts import WEIGHT

PLUGIN = EnginePlugin(
    engine="toysql", built_for=20, sql=SQLFrontEnd("toysql", lift_toysql)
)
```

- `Profile`, `Runtime`, `SQLFrontEnd`, `Lifted`, `Setting`, `Finite`,
  `PLUGIN_API`, `PLUGIN_API_OLDEST`, `plugins`, `installed` and `dialect_tables`
  come from `sverify.engines`.
- `WEIGHT`, `MERGE_A`, `MERGE_B`, `fresh` and `probed_footer_type` come from
  `sverify.engines.parts`.
- `RANGE_GUARD`, `MIN_MOD_GUARD` and `DECIMAL_MOD_38` come from
  `sverify.engines.plan`.
- The warning `ProfilePluginWarning` is `EnginePluginWarning`, in
  `sverify.errors`.

Register the record under the entry-point group `sverify.engines`, where it was
`sverify.profiles`, and reinstall the package:

```toml
[project.entry-points."sverify.engines"]
toysql = "sverify_toysql:PLUGIN"
```

Sverify skips an engine registered only under the old group, with an
`EnginePluginWarning` that names the package
([#5004](https://github.com/AlexanderNenninger/sverify/issues/5004)).
