### Snowflake integer powers in linear size

The Snowflake SQL for an integer power with a constant exponent checks the base once against the range whose powers fit, then multiplies. The SQL for `x ^ 12` drops from 25.6 MB to 822 characters ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).
