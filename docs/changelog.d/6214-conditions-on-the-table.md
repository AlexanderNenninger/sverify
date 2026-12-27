### A condition written on the table itself is read whatever columns go unread

`requires={"t": [t.b > 0]}` was refused with `they belong to another relation` where `t` had a
`timestamp` column, or a struct, `json`, map, binary or unsigned column that the query doesn't
read, and always where `t` is a connection's table. It now states what `_.b > 0` does
([#6214](https://github.com/AlexanderNenninger/sverify/issues/6214)).
