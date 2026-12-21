### Console lineage keeps JSON stdout clean, and an empty scope allows nothing

- `sverify refresh --format json --lineage console`, and any other machine
  format, writes OpenLineage events and the pipeline's own prints to stderr.
  Stdout holds the refresh's document alone
  ([#4275](https://github.com/AlexanderNenninger/sverify/issues/4275)).
- A credential configured with `writes = []` or `reads = []` may write or read
  nowhere, as `Storage(writes=[])` already meant. A sink writing with it is
  out of scope. `Resolver.scope` returns None for a scope the configuration
  omits and an empty tuple for an empty one; it returned an empty tuple for
  both.
