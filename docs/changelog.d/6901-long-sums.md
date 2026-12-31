### A sum of many columns no longer takes minutes to verify and write

Each `+` or `-` in a chain doubled the time that sverify took to read it, both to
prove a query and to write its SQL. A sum of 20 columns took most of a minute. The time
now grows with the number of columns, and the written SQL is the same
([#6901](https://github.com/AlexanderNenninger/sverify/issues/6901)).
