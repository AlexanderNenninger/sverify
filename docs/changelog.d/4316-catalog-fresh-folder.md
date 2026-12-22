### The pipelines template's catalog starts from an empty folder

`scripts/lake.py catalog` now clears its `--out` folder before it writes the site, so switching `SVERIFY_CATALOG_DATA` to `none` no longer leaves the data files of an earlier site, or the pages of a removed table, for the pages workflow to publish ([#4316](https://github.com/AlexanderNenninger/sverify/issues/4316)). A published URL of an earlier snapshot stops answering with the next refresh.
