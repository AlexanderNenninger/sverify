### `check --fix` writes valid code

`check --fix`, `--diff` and the SARIF fixes now place the conditions a proof needs without breaking the file (#4502).

- A `requires=` that unpacks another dict (`{**base}`) is left for you, since a key added after the unpacking would replace it.
- A dict with a trailing comma, and an empty or one-element tuple, keep valid syntax.
- A column whose name is no identifier is written as `_["my col"]`, and `from ibis import _` is added for it.
- Two transforms with one function name each get their own fix.
- `from ibis import _` goes above the first decorator that uses it and below a module docstring, and every fix carries it, so a SARIF fix applies alone.
- The edited file is parsed before it is written; an edit that would not parse is refused with a message.
