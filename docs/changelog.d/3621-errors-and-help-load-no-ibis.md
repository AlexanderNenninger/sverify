### Changed

- `import sverify.errors` and the command's `--help`, `--version` and
  `explain` no longer import Ibis, pyarrow and SQLGlot: `sverify.errors` loads
  each class from where it is defined on first use
  ([#3621](https://github.com/AlexanderNenninger/sverify/issues/3621)).
