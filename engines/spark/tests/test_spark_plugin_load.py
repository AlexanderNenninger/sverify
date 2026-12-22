"""The plugin loads while sverify is still loading (#4492): its eager modules
import nothing that imports sverify's SQL writers."""

import subprocess
import sys

_ONLY_SPARK = """
import importlib.metadata as md
real = md.entry_points
def only(**kw):
    eps = real(**kw)
    if kw.get("group") == "sverify.profiles":
        return [e for e in eps if e.name == "spark"]
    return eps
md.entry_points = only
import sverify
from sverify._engines import DIALECTS
print(*DIALECTS)
"""


def test_the_spark_plugin_loads_on_its_own() -> None:
    out = subprocess.run(
        [sys.executable, "-c", _ONLY_SPARK], capture_output=True, text=True, check=True
    )
    assert out.stdout.split() == ["spark"], out.stderr
