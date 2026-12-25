A stored node counts as changed if its Ibis query has a `union`, or a `CASE`, whose decimal
inputs differ in decimal places, such as a column beside a product of decimals or the
remainder of one. Its stored rows can be wrong
([#5715](https://github.com/AlexanderNenninger/sverify/issues/5715)). Its next refresh computes
it again, or stops if it keeps final time buckets. A `union` of columns with the same decimal
places keeps its plan, and SQL nodes don't change.
