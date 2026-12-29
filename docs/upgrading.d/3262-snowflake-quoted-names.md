Snowflake SQL: list each table's columns with the names Snowflake shows. sverify now refuses
a query that reads a column listed in both upper and lower case, such as `Id`, by another
name than `"Id"`, and one that reads a name which two of its tables list in different cases
([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)).
