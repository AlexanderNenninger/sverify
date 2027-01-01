### sverify-snowflake no longer stops other packages' engines

With `sverify-snowflake` installed, sverify uses that package's checker, and it refused every engine manifest from another
package that names a theorem. Such an engine stopped working, and so did a portable check that names no engine
([#6844](https://github.com/AlexanderNenninger/sverify/issues/6844)).

A manifest that states no version its facts were probed at
([#6843](https://github.com/AlexanderNenninger/sverify/issues/6843)), or an empty list of behaviours for an option
([#6845](https://github.com/AlexanderNenninger/sverify/issues/6845)), is now refused by itself, with its engine's name.
