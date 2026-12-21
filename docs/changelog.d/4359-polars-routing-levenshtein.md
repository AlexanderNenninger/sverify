### Polars routing refuses LEVENSHTEIN

Routing listed `levenshtein` as running on Polars, whose translator always
refuses it. The dependency report and routing now name it as missing, as for
`md5` and `sha256`
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359)).
