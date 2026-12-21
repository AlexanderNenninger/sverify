### The pipelines template's catalog shows only what a table's commit proves

The catalog listed a table's guarantees in the words of the latest
`sverify check`, which describes the code. After a refresh that failed, a
table's page could show a guarantee its stored rows broke. The page and the
table's JSON now take what is proved from the contract the table's last
commit recorded. The check's words remain for what each refresh checks
([#4317](https://github.com/AlexanderNenninger/sverify/issues/4317)).
