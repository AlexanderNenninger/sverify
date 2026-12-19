### Ibis inputs: schemas and NULLs come from the plan

`verify` refuses a `tables=` schema that differs from the one the Ibis
expression reads, column order included, since conditions would name other
columns than the plan reads ([#4324](https://github.com/AlexanderNenninger/sverify/issues/4324)). `Report.output` types a
column non-NULL only where the checker proves it, and a composed
transformation's input is non-NULL only where its plan proves it: Ibis types
`lag()` of a non-NULL column as non-NULL ([#4326](https://github.com/AlexanderNenninger/sverify/issues/4326),
[#4327](https://github.com/AlexanderNenninger/sverify/issues/4327)). An expression that reads two tables of one name, such as
`orders` of two databases, is refused ([#4328](https://github.com/AlexanderNenninger/sverify/issues/4328)).
