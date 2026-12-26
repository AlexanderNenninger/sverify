### `verify` needs no engine package

- `verify` reads the bounds it infers against overflow as Ibis expressions over an Ibis transformation, so it needs no SQL reader for them. With no engine package installed, an Ibis transformation gets the same report as with one, which CI compares ([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)).
- With no engine that runs plans installed, `sv.connect()` and a run that names no engine raise `EngineMissingError`, an `ImportError`, where they raised a plain `ValueError`. The message still names what to install.
