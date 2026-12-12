### Docs: what a SQL front-end's lift returns

The API reference of `SQLFrontEnd` now lists every attribute of the lifted query that sverify reads (`context` and `partial_sums` beside `plan`, `schema` and `differences`) and says that `read` names a dialect SQLGlot knows. [Add an engine from outside](how-to-engine-from-outside.md) checks `sverify.profiles.PLUGIN_API`, as the engine packages do ([#3842](https://github.com/AlexanderNenninger/sverify/issues/3842)).
