### What an engine plugin's store must do is stated and kept

A store's `merge` may refuse the plan with `sverify.errors.UnsupportedError`; the rows are then added up in Arrow. Before, only an internal subclass of the error had that effect, and a plugin's own refusal stopped the refresh ([#6024](https://github.com/AlexanderNenninger/sverify/issues/6024)). The `Store` reference now says that a store's state is a `sverify.engines.Native` or an Arrow table, not any object ([#6023](https://github.com/AlexanderNenninger/sverify/issues/6023)).
