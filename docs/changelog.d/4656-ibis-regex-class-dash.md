### Ibis regular expressions read a dash at the edge of a class

`t.phone.re_search("^[a-z0-9-]+$")`, `re_extract` and `re_replace` now read a
`-` that starts or ends a character class, as the SQL forms already did, so a
condition written in Ibis proves where its SQL form does
([#4656](https://github.com/AlexanderNenninger/sverify/issues/4656)).
