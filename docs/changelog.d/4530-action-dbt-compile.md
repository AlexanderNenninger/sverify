### The check action compiles each dbt project to its own directory

- A dbt project that fails to compile now fails its own target with exit
  code 8, and the action checks the other targets and merges their SARIF. It
  stopped at the first failure before
  ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).
- The action compiles with `--full-refresh` into a directory of its own and
  checks that manifest, so an incremental model is checked and a configured
  `target-path` can't leave an obsolete manifest to check.
