"""`sverify suggest` / `check --fix` edit placement (#4502 Z20, Z59-Z63, Z100):
`place` on fake applications, so no checker runs."""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path
from types import SimpleNamespace as NS

from sverify.cli._suggest import place


def _transform(src: str, name: str):
    ns: dict = {}
    exec(compile(src, f"<{name}>", "exec"), ns)  # noqa: S102 - the test's own code
    return ns[name]


def _app(fn, table="t", column="x", code="_.x < 5", name=None):
    need = NS(table=table, column=column, op="<", sql="x < 5", code=code)
    t = NS(fn=fn, name=name or fn.__name__)
    return NS(
        name=t.name,
        transform=t,
        report=NS(needs=[need], _dialect="ibis"),
        params={table: "t"},
    )


def _file(tmp_path: Path, body: str):
    """The file at `tmp_path`, and one fake application per `def` in it
    (found at the file's own lines, so `_decorator` matches them)."""
    path = tmp_path / "p.py"
    path.write_text(textwrap.dedent(body))
    return path


def _fn(path: Path, name: str, nth: int = 0):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    node = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name][nth]

    def f(t): ...

    f.__name__ = name
    f.__code__ = f.__code__.replace(co_firstlineno=node.decorator_list[0].lineno)
    return f


def _place(path, *apps):
    plan = place(path, list(apps))
    if plan.text is not None:
        ast.parse(plan.text)
    return plan


def test_unpacked_requires_is_left_to_the_user(tmp_path):
    path = _file(
        tmp_path,
        """
        import sverify as sv
        base = {}

        @sv.transform(requires={**base})
        def f(t): ...
        """,
    )
    plan = _place(path, _app(_fn(path, "f")))
    [fix] = plan.fixes
    assert plan.text is None and not fix.placed and "unpacks" in (fix.why or "")


def test_a_trailing_comma_keeps_the_dict_valid(tmp_path):
    path = _file(
        tmp_path,
        """
        import sverify as sv

        @sv.transform(requires={"a": [1],})
        def f(t, u): ...
        """,
    )
    plan = _place(path, _app(_fn(path, "f")))
    assert plan.text is not None and '{"a": [1], "t": [_.x < 5],}' in plan.text


def test_a_one_code_tuple_gets_its_comma(tmp_path):
    path = _file(
        tmp_path,
        """
        import sverify as sv

        @sv.transform(requires=())
        def f(t): ...
        """,
    )
    plan = _place(path, _app(_fn(path, "f")))
    assert plan.text is not None and "requires=(_.x < 5,)" in plan.text


def test_a_non_identifier_column_is_indexed_and_imported(tmp_path):
    path = _file(
        tmp_path,
        """
        import sverify as sv

        @sv.transform()
        def f(t): ...
        """,
    )
    plan = _place(path, _app(_fn(path, "f"), column="my col", code="_['my col'] < 5"))
    assert plan.text is not None
    assert "from ibis import _\n" in plan.text and "_['my col'] < 5" in plan.text


def test_two_transforms_with_one_name_each_get_their_own_fix(tmp_path):
    path = _file(
        tmp_path,
        """
        import sverify as sv

        def a():
            @sv.transform()
            def f(t): ...

        def b():
            @sv.transform()
            def f(t): ...
        """,
    )
    one, two = _fn(path, "f", 0), _fn(path, "f", 1)
    apps = [_app(one, code="_.x < 5"), _app(two, code="_.x < 7")]
    plan = _place(path, *apps)
    assert plan.text is not None
    first, second = plan.text.split("def b")
    assert "_.x < 5" in first and "_.x < 7" in second


def test_the_import_precedes_the_decorator_and_goes_in_each_fix(tmp_path):
    path = _file(
        tmp_path,
        '''
        """Module docstring."""
        import sverify as sv

        @sv.transform()
        def f(t): ...

        @sv.transform()
        def g(t): ...

        import os
        ''',
    )
    plan = _place(path, _app(_fn(path, "f")), _app(_fn(path, "g")))
    assert plan.text is not None
    assert plan.text.count("from ibis import _") == 1
    assert plan.text.index("from ibis import _") < plan.text.index("@sv.transform")
    assert plan.text.lstrip().startswith('"""Module docstring."""')
    for fix in plan.fixes:
        assert any("from ibis import _" in e[2] for e in fix.edits)


def test_an_import_below_the_decorator_is_not_the_anchor(tmp_path):
    path = _file(
        tmp_path,
        """
        @sv.transform()
        def f(t): ...

        import sverify as sv
        """,
    )
    plan = _place(path, _app(_fn(path, "f")))
    assert plan.text is not None
    assert plan.text.index("from ibis import _") < plan.text.index("@sv.transform")


def test_without_imports_the_import_goes_below_the_docstring(tmp_path):
    path = _file(
        tmp_path,
        '''
        """Module docstring."""

        @sv.transform()
        def f(t): ...
        ''',
    )
    plan = _place(path, _app(_fn(path, "f")))
    assert plan.text is not None
    assert plan.text.index("Module docstring") < plan.text.index("from ibis import _")
