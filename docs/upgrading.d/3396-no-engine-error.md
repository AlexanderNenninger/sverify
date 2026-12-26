If your code catches the `ValueError` that `sv.connect()`, or a run without an
`engine`, raised where no engine is installed, catch
`sverify.errors.EngineMissingError`, an `ImportError`, in its place
([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)). A
`SVERIFY_ENGINE` that names no engine, and several engines with none chosen,
still raise `ValueError`.

```python
import sverify as sv
from sverify.errors import EngineMissingError

try:
    con = sv.connect()
except EngineMissingError as e:
    print(e)  # names the extra to install
```
