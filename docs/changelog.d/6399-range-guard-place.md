### A SQL `RANGE` frame inside a `CASE`, `AND` or `OR` needs a bound on its key

A window with a `RANGE` frame and an offset over an integer key was proved where a `CASE` read its value only on some rows, such as `CASE WHEN qty BETWEEN 0 AND 1000 THEN count(*) OVER (ORDER BY qty RANGE BETWEEN 2 PRECEDING AND CURRENT ROW) END` or `qty > 0 AND count(*) OVER (…) > 1`. DuckDB computes the frame's bound on every row, so a key at the end of its type stopped the proved query ([#6399](https://github.com/AlexanderNenninger/sverify/issues/6399)). The report now gives the possible runtime error, and a bound on the key, such as `requires={"t": ["qty BETWEEN 0 AND 1000"]}`, proves it.

The plan of every SQL query with such a frame changes, as the check now stands above the window. A stored table with one is computed again once, on its next refresh. Where its source no longer gives every row, the refresh stops instead, and the stored rows stay.
