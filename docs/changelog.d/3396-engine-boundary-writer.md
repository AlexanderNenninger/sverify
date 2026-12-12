### Engine packages write SQL and read plans with published names

A name two engine packages use is now published for plugins
([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396), ruling 403,
amendment J):
- `sverify.profiles` exports the guard messages `MIN_MOD_GUARD` and
  `RANGE_GUARD`, and `DECIMAL_MOD_38`, the model's refusal of a decimal `%`
  past 38 digits.
- `sverify.sql_lift` exports what a dialect's translations build with: `E`,
  `fn`, `literal`, `RULES`, `IS_PREDICATES`, `read_once` and
  `SqlUnsupported`.
- `sverify.sql.core` exports `render` and `entry`, the generated lowering's
  templates.
- `sverify.engines.plan` adds `function_names`, `quantile_fraction` and the
  model's decimal types `sum_digits`, `avg_digits` and `mod_digits`.

Each of these is outside the 1.x promise. `PLUGIN_API` is now 10.
`import sverify.profiles` no longer loads pyarrow, and `import
sverify.engines.plan` loads the engines and the SQL writer only when a name
that needs them is read.
