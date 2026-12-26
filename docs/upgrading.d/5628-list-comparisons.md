A plan that orders lists or structs (`<`, `<=`, `>`, `>=`, `BETWEEN`, `greatest`, `least`) under
`semantics="duckdb"` is no longer proved, and its run is refused. Its result was the portable
one, NULL where a NULL element decides the order, and not DuckDB's. To keep that result, verify
the plan with `semantics="portable"`, the default:

```python
report = sv.verify(query)
```
