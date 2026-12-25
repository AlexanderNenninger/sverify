A `TIME WITH TIME ZONE` column is refused, where sverify read it as a `TIME` without its offset.
Convert it in a view, or in the query that reads the source, for what you do with it:

```sql
CREATE VIEW shops_v AS
SELECT
  id,
  opens::TIME AS opens_clock,                -- the clock time, as sverify read it before
  CAST(opens AS VARCHAR) AS opens_text,      -- to compare for equality, group or join
  extract('epoch' FROM opens::TIME) - extract('timezone' FROM opens) AS opens_order,
  extract('timezone' FROM opens) AS opens_offset
FROM shops
```

`ORDER BY opens_order, opens_offset DESC` is DuckDB's order of the column. If a stored table comes
from a query that sorted, compared or joined on such a column, compute it again from the view.
