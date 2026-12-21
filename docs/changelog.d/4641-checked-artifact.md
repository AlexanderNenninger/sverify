### A transform proves again when the engines or the checker change

A `@transform` called again used to return the proof of its first call while
its inputs were unchanged, even after a new engine package was installed or
`SVERIFY_CHECKER` named another checker. Each call now proves under the
engines and the checker in use; an unchanged call still starts no checker
process, since the checker's answers stay cached by the request sent. Each
call also keeps its own report in `.report`: running one call's report no
longer changes another's
([#4641](https://github.com/AlexanderNenninger/sverify/issues/4641)).
