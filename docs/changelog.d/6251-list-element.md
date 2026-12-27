### An element of a list on Polars, over large row groups

- `l[k]` on Polars gave another row's element, with no error, where the lists of one Parquet row group held more than 2^32 elements in all, such as a million rows with lists of 5,000 numbers. Delta and Iceberg tables are read the same way. The report said `proved`. sverify now slices each list before it reads the element, which gives the right one and takes longer: 54 ms instead of 13 ms for 10 million lists of 3 on the streaming engine ([#6251](https://github.com/AlexanderNenninger/sverify/issues/6251)).
- `strpos`, and what is written with it such as a search for a text, splits the text on Polars and reads the first part the same way.
