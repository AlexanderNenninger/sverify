### A domain error names the infinity behind it

For a product, a quotient, a sum or a remainder of doubles whose operands are expressions, such as `ln(d) / d`, a report now says which NaN it means: "NaN from ±inf divided by ±inf: bound the columns in requires" ([#6691](https://github.com/AlexanderNenninger/sverify/issues/6691)). It said so only for `x + y`, `x - y` and `x * y` of two columns. A guard such as `d > 0` still admits an infinite `d`, so the plan is not proved until `d` is bounded.
