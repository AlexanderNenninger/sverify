### Result equality compares what the columns hold

`equivalent().equal(a, b)` compared the values of two results and not the types of their
columns, so an integer column `[1, 0]` equalled a Boolean one `[True, False]`, and an
integer column a double one. Columns of another kind now differ, in words
(`column c: types int64 and bool`). Integer and string widths, and dictionaries, are one kind
([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).
