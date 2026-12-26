An engine plugin's dialect has the engine's name. If your plugin writes another engine's SQL, rename the dialect; otherwise writing SQL for the engine raises `PluginConflictError`:

```python
from dataclasses import replace

from sverify.sql import dialect_of

PLUGIN = EnginePlugin(engine="acme", dialect=lambda: replace(dialect_of("duckdb"), name="acme"), ...)
```
