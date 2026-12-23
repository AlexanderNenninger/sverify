### `--format json` is one compact document per line

`sverify check`, `refresh` and `explain` print one compact JSON document per line with `--format json`, for any number of targets. One target printed an indented document before. A reader of the whole output of one target keeps working, and one that looked for a `{` alone on a line reads the last line that is a JSON object instead ([upgrading](upgrading.md); [#4944](https://github.com/AlexanderNenninger/sverify/issues/4944)). The `pipelines` template's `scripts/lake.py` does.
