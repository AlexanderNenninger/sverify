### Spark: no variable substitution in the written SQL

sverify's Spark session now turns `spark.sql.variable.substitute` off, and a run on a session that has it on is refused. With it on, Spark replaced `${name}` inside a string literal with a setting's value: a string `'${spark.sql.session.timeZone}'` came back as `'UTC'` ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).
