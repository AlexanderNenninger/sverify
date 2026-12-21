### sverify-dbt reads a package's files from the package

A dependency's seed is typed from its own CSV, not from a file of the same path in your project, and a seed whose CSV cannot be read is no longer typed from a partial YAML. Findings on a dependency's model name its file under `dbt_packages/` ([#4528](https://github.com/AlexanderNenninger/sverify/issues/4528)).
