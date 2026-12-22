- Every checker mode that writes a plan (`--write`, `--write-sorts`,
  `--write-engine`) refuses a window measure whose filter the written plan
  can't carry; `--write` and `--write-sorts` used to drop it. A plan the
  checker wrote for DuckDB, with `IGNORE NULLS` on a window `FIRST`, now reads
  back ([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441)).
