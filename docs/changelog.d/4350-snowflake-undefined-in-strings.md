### Snowflake array results keep strings that contain `undefined`

The Snowflake runner turned `undefined` inside a string of a returned array
into `null` (`["x,undefined,y"]` became `["x,null,y"]`). It now replaces only
the bare `undefined` values Snowflake writes for NULL
([#4350](https://github.com/AlexanderNenninger/sverify/issues/4350)).
