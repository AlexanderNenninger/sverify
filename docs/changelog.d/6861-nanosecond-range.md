### A nanosecond column may hold every year from 1 to 9999

The checker took a timestamp column with nine digits to lie between 1677 and
2262, the years that 64 bits of nanoseconds hold. A source may hold other
years: Snowflake's `TIMESTAMP_NTZ` has nine digits by default and stores
2300-01-01. The checker now assumes the calendar, 0001-01-01 to 9999-12-31, as
it does for every other precision. No proof is known to have been wrong,
because everything that could show the range, such as `year` of such a column
or a comparison with a constant, is still refused
([#6861](https://github.com/AlexanderNenninger/sverify/issues/6861)).
