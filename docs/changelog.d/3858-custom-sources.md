### Custom sources: relative paths and audit errors

- `from_files` reads a relative path, from the directory it named when the
  source was built. It raised "URI has empty scheme" before
  ([#3858](https://github.com/AlexanderNenninger/sverify/issues/3858)).
- When `refresh(audit=True)` finds that a `Source`'s batches miss rows, the
  `AuditError` names the source and the assumption it states (`assumes`),
  and tells you to fix the source. It blamed "the change feed" and pointed to
  sverify's issue tracker before.
