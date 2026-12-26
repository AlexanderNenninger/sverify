An engine plugin's dialect has the engine's name. If your plugin writes another engine's SQL, rename the dialect; otherwise writing SQL for the engine raises `PluginConflictError`:

```python
from dataclasses import replace

from sverify_duckdb import PLUGIN as DUCKDB

PLUGIN = EnginePlugin(engine="acme", dialect=lambda: replace(DUCKDB.dialect(), name="acme"), ...)
```
