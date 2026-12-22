### A schema file's `on`, `yes` and `no` are column names

`--schema` read a YAML file with PyYAML's YAML 1.1 rules, where an unquoted `on`, `yes`,
`no` or `off` is a Boolean. Two columns called `on` and `yes` became one column named
`True`, and the query was checked against the wrong schema. Only `true` and `false` are
Booleans now ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).
