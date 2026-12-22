### An immutable source builds a graph

- A source that takes no new attribute, such as a named tuple of `name`,
  `schema`, `latest`, `snapshot` and `changes`, builds a graph. sverify kept
  each source's node in an attribute it set on the source, which such a
  source refused; the graph keeps that map itself
  ([#4938](https://github.com/AlexanderNenninger/sverify/issues/4938)).
