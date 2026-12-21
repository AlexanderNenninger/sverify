### Snowflake integer powers in linear size

The Snowflake SQL for an integer power with a constant exponent checks the base once against the range whose powers fit, then multiplies. The expression for `x ^ 12` drops from 14,083,110 characters to 191 ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).
