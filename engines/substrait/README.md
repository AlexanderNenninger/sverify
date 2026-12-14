# Substrait's profile

`Profile.substrait` states what Substrait's function YAMLs allow, their own
looseness, as a profile beside the portable semantics and the engines' profiles
([engine profiles](../../docs/engine-profiles.md)). Plans verify under
it with `verify(semantics="substrait")`. There is no engine to run, so the
plugin is sverify's own (`python/src/sverify/_builtin/substrait.py`).

- `Sverify/Substrait/` and `lakefile.toml`: the Lake package
  `sverify-substrait`, on the core alone
  ([the proof map](../../docs/proofs.md)).
