### SQLGlot 30.35 or later is required

sverify now requires `sqlglot>=30.35.0,<30.36`, where it required `>=30.8.0`. The
floor is the version the tests run, so sverify no longer installs beside SQLMesh,
which pins 30.8 (maintainer's ruling, 2026-12-13). With it, the SQL lift lifts
`a UNION b INTERSECT c` and a `SEMI` or `ANTI JOIN … USING` with its key unqualified,
which it refused before
([#3578](https://github.com/AlexanderNenninger/sverify/issues/3578)).
