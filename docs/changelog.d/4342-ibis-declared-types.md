### Ibis operations whose DuckDB SQL leaves Ibis's declared type are listed in D74

The Ibis frontend follows the types Ibis declares. D74 now lists three
operations whose DuckDB SQL from Ibis computes at another type (rulings 465
and 466, [D74](decisions.md#d74-the-ibis-frontend-refines-ibis-on-duckdb)):

- Integer `+`, `-` and `*` of operands narrower than Ibis's result type: Ibis
  on DuckDB raises past the operands' width
  ([#4342](https://github.com/AlexanderNenninger/sverify/issues/4342)).
- `epoch_seconds` inside an expression: Ibis on DuckDB keeps the fraction of
  the second ([#4347](https://github.com/AlexanderNenninger/sverify/issues/4347)).
- A decimal `mean`: Ibis on DuckDB computes a double
  ([#4348](https://github.com/AlexanderNenninger/sverify/issues/4348)).

Plans and results don't change. [The Ibis frontend's table](portable-semantics.md#the-ibis-frontend)
gives the cast or truncation that makes each agree.
