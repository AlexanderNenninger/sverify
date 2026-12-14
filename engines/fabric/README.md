# Fabric Warehouse

This folder holds work in development on reading T-SQL as Microsoft
Fabric's Warehouse computes it
([#3016](https://github.com/AlexanderNenninger/sverify/issues/3016)).
Its package, `sverify-fabric`, is not published, and Fabric comes after 1.0,
outside the 1.x promise ([`docs/stability.md`](../../docs/stability.md)).
From a checkout, `uv sync` at the root installs it with the other workspace
members ([`docs/development.md`](../../docs/development.md)).

Its design is ruling F370 ([`docs/decisions/F370.json`](../../docs/decisions/F370.json)):
the T-SQL lift translates each construct into the core's operations at the
portable profile's options, with a fact behind it, or refuses it. The Warehouse adds
no core option and has no profile yet.

- [`src/sverify_fabric/`](src/sverify_fabric/): the package. Where it is
  installed, it adds the `fabric` plugin and its `tsql` dialect to
  `sverify.sql`. `RULES` in [`sql.py`](src/sverify_fabric/sql.py) lists
  the constructs the lift reads, each with the fact behind it, and the
  module's docstring says how each reads. The lift refuses every other
  construct and names #3016. A plan read from T-SQL is verified under the
  portable semantics; `semantics="fabric"` is refused, since the Warehouse has no
  profile (F370 C4).
- [`tests/`](tests/): one query per construct with the rows the portable profile's
  evaluation of the lifted plan gives,
  the refusals, and the census's example items as golden tests.
- [`facts/`](facts/): what the Warehouse does, as engine facts
  ([`fact.schema.json`](../fact.schema.json)). They cite Microsoft's
  documentation. A fact a run on Fabric has confirmed adds a `probe` entry
  to its provenance, "probe on Fabric, recorded privately", with the date and
  nothing else. No lift rule reads a construct before its fact has that entry
  (F370 C3). Gate #746 leaves the Warehouse out (`UNGATED` in `sverify_dev.facts`) until it has a Lean profile.
- [`census.json`](census.json): the constructs T-SQL items use, counted
  with SQLGlot's `tsql` reader by `sverify_dev.tsql_census`. The sources are
  Weaverstack's example project, a generated Weaverstack stress estate, and
  SQLGlot's own T-SQL tests at the pinned version. The census decides which
  facts and which lift slice come next.

To count again, for example after a SQLGlot upgrade:

```bash
cd python
uv run python -m sverify_dev.tsql_census --sqlglot \
  --source "weaverstack@86d6beb example=PATH/TO/weaverstack/examples/workspaces/Weaver Example" \
  --write
```

Fabric's probe results, recordings and fuzzing results stay private, in a
private evidence repository, as Snowflake's do
([`engines/README.md`](../README.md)): the maintainer ruled so on 2026-12-06.
