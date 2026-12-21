### sverify-dbt reads more of a dbt project as dbt does

- A DuckDB source whose `external_location` is in its `config`, not only its
  `meta`, is typed from its files
  ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).
- Two relations that would share a generated table name, such as a model
  `dim_v2` and version 2 of `dim`, each get their own, so their reader is no
  longer refused.
- A test that stores its failures is never skipped from `dbt build`: skipped,
  it leaves its failure table as the last run wrote it.
- A `ref` that names a package or a version attaches a test to that relation,
  not to the first model of the name.
