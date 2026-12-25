# <picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/logo-dark.svg"><img src="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/logo.svg" alt="" width="40" height="40"></picture> sverify-polars

> Sverify-polars is a working prototype, and so is sverify, which it extends.
> Their proofs and code still need a human audit before anyone relies on their
> results.

Polars is an engine of [sverify](https://alexandernenninger.github.io/sverify/).
A plan sverify proved runs as a Polars lazy frame on Polars's streaming
engine, with a shim where Polars differs from the portable semantics. Tests cover the
shims ([what a proved run covers](https://github.com/AlexanderNenninger/sverify/blob/v0.12.1/docs/trusted-base.md#what-a-proved-engine-run-covers)).

Install it with `pip install sverify[polars]`, which brings Polars and NumPy
(`sverify-polars[run]`). `sverify-polars` alone carries the plugin and the
facts. That is enough to verify under `semantics="polars"` without Polars:
the report gives the verdict under Polars's profile beside the portable one
(#2545). Sverify finds the package through its `ProfilePlugin` in the
entry-point group `sverify.profiles`.

The directory holds the whole engine package:

- `src/sverify_polars/`: the plugin (`PLUGIN`), the translation to lazy
  frames (`engine`) and the shims (`shims`).
- `facts/`: what Polars does at each of the core's options, the evidence
  for `Profile.polars` ([Polars's characterization](https://github.com/AlexanderNenninger/sverify/blob/v0.12.1/engines/polars/facts/README.md)).
- `probes/`: the probes' recordings the facts cite.
- `tests/`: its tests, which run in sverify's test session
  (`python/pyproject.toml`'s `testpaths`).
- `Sverify/Polars/` and `lakefile.lean`: its Lean half, the Lake package
  `sverify-polars`, on the core, the analysis and engines-common alone
  ([the proof map](https://github.com/AlexanderNenninger/sverify/blob/v0.12.1/docs/proofs.md)). It holds the choice table, the
  shims and their lemmas, `Profile.polars` and the `Engine` value.
