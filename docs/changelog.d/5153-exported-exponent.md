### Exported conditions state large whole numbers exactly

A `Decimal` bound above about 1.4×10¹⁴ that ends in zeros could be exported with an exponent,
which DuckDB reads as a double: `_.h >= Decimal("158444026813430")` was written so that it
read as 158444026813430.016. This affected the ODCS export, the OpenLineage facet and a
sink's contract record. The number is now written in full where the exponent doesn't read
back as the same value
([#5153](https://github.com/AlexanderNenninger/sverify/issues/5153)).
