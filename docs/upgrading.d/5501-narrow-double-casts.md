A cast of a double to `INTEGER`, `SMALLINT` or `TINYINT`, such as
`CAST(round(x) AS INTEGER)`, needs a bound that fits the type. A plan whose bound is wider was
`proved` and is now `unproved`, since a value outside the range stops the run on the engine
([#5501](https://github.com/AlexanderNenninger/sverify/issues/5501)). A plan that states no
bound on `x` was `unproved` already.

| The cast | The bound you state | Now |
|---|---|---|
| `CAST(floor(x) AS SMALLINT)`, also in a `WHERE` | `x BETWEEN 0 AND 1000000` | `unproved` |
| `CAST(round(x) AS INTEGER)` | `x BETWEEN 0 AND 1e10` | `unproved` |
| `CAST(round(x * 100) AS INTEGER)` | `x BETWEEN 0 AND 1e10` | `unproved` |
| `CAST(round(SUM(x)) AS INTEGER)` | `x BETWEEN 0 AND 1000000`, at most a million rows | `unproved` |
| `CAST(round(x) AS SMALLINT)` | `x BETWEEN 0 AND 100` | `proved`, as before |

Change one of these:

- State the bound your data keeps, if it fits the type:
  `requires={"t": ["x BETWEEN -32768 AND 32767"]}`. Sverify checks it before the run.
- Cast to a wider type that your bound fits: `INTEGER` for values up to 1000000, `BIGINT` for
  values up to 1e10.
- Keep the rows outside the range and give them NULL:
  `CASE WHEN x BETWEEN -32768 AND 32767 THEN CAST(floor(x) AS SMALLINT) END`.
- Clamp them: `CAST(floor(least(greatest(x, -32768), 32767)) AS SMALLINT)`. This changes the
  result without a message: 40000 becomes 32767, and so does NaN; NULL becomes -32768.
