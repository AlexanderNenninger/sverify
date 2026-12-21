### sverify-dbt says why a foreign key to an ephemeral model is not assumed

- A `relationships` or `foreign_key` test whose parent is an ephemeral model is
  listed among the assumptions left out, with the reason: dbt inlines the
  parent, so there is no table to refer to
  ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).
- The incremental note says the check reads the SQL as compiled, and that a
  filter which does not read `{{ this }}` is seen only with
  `dbt compile --full-refresh`.
