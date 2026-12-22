### The check action reads a dbt project's catalog again

The action compiles a dbt project into a directory of its own, and its `sverify-dbt check` then found no `catalog.json` there: seeds had no column types, so every model that reads one was refused and no test was proved. The action now copies the project's `target/catalog.json` next to the compiled manifest. A workflow that ran `dbt docs generate` before the action on 0.11.0.dev builds since 2026-12-20 gets its proved tests back.
