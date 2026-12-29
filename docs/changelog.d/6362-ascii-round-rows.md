### Plans with `ascii`, `ilike` or `round` can be `proved`

Each engine's profile now says what the engine does with text outside ASCII in
`ascii`, `reverse`, `ilike`, `levenshtein` and regular expressions, and that
`round` makes no integer conversion. A route for a plan with one of them was
always `tested`, because no row said so. It is now `proved` where nothing else
in the plan is only tested. Text outside ASCII is refused as before
([#6362](https://github.com/AlexanderNenninger/sverify/issues/6362)).
