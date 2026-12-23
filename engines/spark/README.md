# <picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/logo-dark.svg"><img src="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/logo.svg" alt="" width="40" height="40"></picture> sverify-spark

Sverify-spark is a working prototype, and so is sverify, which it extends.
Their proofs and code still need a human audit before anyone relies on their
results.

Spark is an engine of [sverify](https://alexandernenninger.github.io/sverify/).
Sverify writes a proved plan as Spark SQL, with a shim where Spark differs
from the portable semantics, and runs it on a Spark session under ANSI mode. Tests
cover the shims ([what a proved run covers](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/trusted-base.md#what-a-proved-engine-run-covers)).

`pip install sverify[spark]` installs the package with PySpark.
`sverify-spark` alone writes Spark SQL (`sverify_spark.dialect.SPARK`)
without PySpark. Sverify finds the package through its `ProfilePlugin` in
the entry-point group `sverify.profiles`.

The directory holds the whole engine package:

- `src/sverify_spark/`: the plugin (`PLUGIN`), the dialect (`dialect`:
  `SPARK`, `SPARK_CONF`) and the runner on a Spark session (`engine`).
- `facts/`: what Spark does at each of the core's options, the evidence for
  `Profile.spark` ([Spark's characterization](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/engines/spark/facts/README.md)).
- `probes/`: the probes' and the fuzzer's recordings the facts cite.
- `tests/`: its tests, which run in sverify's test session
  (`python/pyproject.toml`'s `testpaths`).
- `Sverify/Spark/` and `lakefile.lean`: its Lean half, the Lake package
  `sverify-spark`, on the core, the analysis and engines-common alone
  ([the proof map](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/proofs.md)). It holds the choice table, the
  shims and their lemmas, `Profile.spark` and the `Engine` value.
