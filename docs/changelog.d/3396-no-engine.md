### `verify` needs no engine package

- `verify` reads the bounds it infers against overflow as Ibis expressions over an Ibis transformation, so it needs no SQL reader for them. With no engine package installed, an Ibis transformation gets the same report as with one, but for the evidence of an installed engine ([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)).
- With no engine that runs plans installed, `sv.connect()` and a run that names no engine raise `EngineMissingError`, an `ImportError`, where they raised a plain `ValueError`. The message still names what to install.
- A computation on a `decimal(38, 38)` column that may overflow now gets its bounds suggested, such as `±0.49999…` for `s + s`, where it had a general hint. With the exact bound, `s * 3` is proved where it was not.
