### One SQLGlot range for users and development

sverify requires `sqlglot>=30.35.0,<30.36`, where it required `<30.18`, and its development
environment resolves inside that range, so users and the tests run the same SQLGlot
([#2955](https://github.com/AlexanderNenninger/sverify/issues/2955)). The floor is the
tested version, so sverify no longer installs beside SQLMesh, which pins 30.8
([#3578](https://github.com/AlexanderNenninger/sverify/issues/3578)).

Ibis 12.0.0's DuckDB `create_table` fails with SQLGlot 30.18 and later, a DuckDB syntax
error at `DROP VIEW IF EXISTS` ([SG-7](upstream/bugs/SG-7.json)). sverify doesn't call it.
Code that does pins `sqlglot<30.18` until the Ibis release after 12.0.0.
