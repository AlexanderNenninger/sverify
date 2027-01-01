`sverify-dbt check --format json`: a model without tests, constraints or an enforced contract
has the `status` `ok`, where it had `proved`, and so has the whole document if no model has any.
A script that counts proved models must not count these. The status of an item may be `ok` in
`cli.schema.json` now ([#6915](https://github.com/AlexanderNenninger/sverify/issues/6915)).
