### An element of a very long list column on Polars

- `l[k]` on Polars gave another row's element where the lists of one of Polars's chunks held more than 2^32 elements in all, such as a million lists of 4,096 numbers, with no error. sverify now slices each list first, which reads the right one ([#6251](https://github.com/AlexanderNenninger/sverify/issues/6251)). The first part of a split text (`split_part(s, t, 1)`) is read the same way.
