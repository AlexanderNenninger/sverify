### `strlen` and `octet_length` run on Polars and Spark

`strlen(s)` and `octet_length(encode(s))`, the number of UTF-8 bytes of a string, now run on Polars and Spark too. So does a condition on ASCII text in the SQL that sverify prints for it, `"s" IS NULL OR (strlen("s") = length("s"))`, whose run stopped with "the black box strlen is not yet supported on polars" ([#6642](https://github.com/AlexanderNenninger/sverify/issues/6642)).

`ascii(NULL)` no longer stops a verified run on Polars with a `SchemaError`.
