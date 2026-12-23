### Snowflake's SQL writer comes with `sverify-snowflake`

- Breaking: Snowflake's SQL writer moved from sverify to the `sverify-snowflake`
  package, which `pip install 'sverify[snowflake]'` installs
  ([#3872](https://github.com/AlexanderNenninger/sverify/issues/3872)). Without
  it, `dialect="snowflake"` raises `EngineMissingError`, which names the extra.
  `from sverify.sql.snowflake import SNOWFLAKE` becomes
  `from sverify_snowflake.dialect import SNOWFLAKE` ([upgrading](upgrading.md#from-011-to-012)).
- The writer's refusals of what Snowflake does not run yet point to the open
  coverage issues, as the other engines' do.
- `PLUGIN_API` is now 17: sverify no longer carries Snowflake's writer, so a
  `sverify-snowflake` from an earlier release cannot load. Engine packages need
  the same release.
