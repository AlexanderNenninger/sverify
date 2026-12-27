### Iceberg equality deletes: the refusal names its reason

Reading an Iceberg table with equality deletes that sverify can't read said only that it can't. It names the condition now: a default name mapping, partition fields in any spec, a nested field renamed, or a delete on a column the table dropped ([#5929](https://github.com/AlexanderNenninger/sverify/issues/5929)). A delete on a dropped column stopped with a `KeyError` from inside sverify before; it is a `ValueError` that names the field id.
