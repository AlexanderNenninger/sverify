### The pipelines template's refresh stops after a failed check

- The template's `refresh --check` runs the check with `--require-proved` and writes no table after a failed check or an unproved node ([#5962](https://github.com/AlexanderNenninger/sverify/issues/5962)).
- The preview's cleanup deletes only a `staging/pr-<n>` stage, `catalog` clears only a folder it generated (it marks one with `.sverify-catalog`), and `scripts/publish-data.sh` pushes only the stage's folder ([#5919](https://github.com/AlexanderNenninger/sverify/issues/5919), [#5920](https://github.com/AlexanderNenninger/sverify/issues/5920)).
- The catalog's default query quotes the table's name, a table or pipeline page never overwrites another, and the status pages read stepped and unquoted schedules ([#5958](https://github.com/AlexanderNenninger/sverify/issues/5958), [#5959](https://github.com/AlexanderNenninger/sverify/issues/5959), [#5960](https://github.com/AlexanderNenninger/sverify/issues/5960)).
