"""Scans of one S3 directory with different credentials aren't attached at once: DuckDB
takes the secret of the longest scope that matches a path, and of two with one scope
the same one every time (#6238)."""

import itertools
from types import SimpleNamespace
from typing import Any

import pytest

from sverify.engines import Native
from sverify_duckdb import scan as scan_module
from sverify_duckdb.scan import attach_secret as _attach_secret

_names = itertools.count()


class _Db:
    def __init__(self):
        self.executed = []

    def execute(self, sql, params=None):
        self.executed.append((sql, params))


def _scan(key, directory="t", storage=None):
    """A scan of `s3://b/<directory>/` with those credentials, or with none (the
    credential chain) for `key` None. `storage` is the one `Storage` it shares."""
    options = {} if key is None else {"AWS_ACCESS_KEY_ID": key, "AWS_SECRET_ACCESS_KEY": "x"}
    storage = storage or SimpleNamespace(options=lambda: options)
    return SimpleNamespace(files=(f"s3://b/{directory}/a.parquet",), equality=(), storage=storage)


def _attach(db: _Db, scan: Any) -> str:
    name = f"s{next(_names)}"
    _attach_secret(db, scan, name)  # pyrefly: ignore[bad-argument-type]
    return name


@pytest.fixture(autouse=True)
def _nothing_held():
    yield
    held = dict(scan_module._HELD)
    scan_module._HELD.clear()
    assert not held


def test_other_credentials_for_a_held_directory_are_refused_until_it_is_released():
    db = _Db()
    first = _attach(db, _scan("one"))
    with pytest.raises(RuntimeError, match="other S3 credentials"):
        _attach(db, _scan("two"))
    assert len([e for e in db.executed if "CREATE" in e[0]]) == 1
    scan_module._release(first)
    scan_module._release(_attach(db, _scan("two")))


def test_the_same_credentials_share_a_directory():
    db = _Db()
    first, second = _attach(db, _scan("one")), _attach(db, _scan("one"))
    scan_module._release(first)
    with pytest.raises(RuntimeError, match="other S3 credentials"):
        _attach(db, _scan("two"))
    scan_module._release(second)


def test_another_directory_has_its_own_scope():
    db = _Db()
    names = [_attach(db, _scan("one")), _attach(db, _scan("two", "u"))]
    for n in names:
        scan_module._release(n)


@pytest.mark.parametrize("inner_first", [True, False])
def test_a_directory_inside_another_is_refused_with_other_credentials(inner_first):
    db = _Db()
    outer, inner = _scan("one", "t"), _scan("two", "t/p=1")
    first, second = (inner, outer) if inner_first else (outer, inner)
    held = _attach(db, first)
    with pytest.raises(RuntimeError, match="other S3 credentials"):
        _attach(db, second)
    scan_module._release(held)


def test_a_directory_inside_another_with_the_same_credentials_is_allowed():
    db = _Db()
    names = [_attach(db, _scan("one", "t")), _attach(db, _scan("one", "t/p=1"))]
    for n in names:
        scan_module._release(n)


def test_a_credential_chain_scan_beside_a_keyed_one_is_refused_in_the_same_directory():
    db = _Db()
    held = _attach(db, _scan("one"))
    with pytest.raises(RuntimeError, match="other S3 credentials"):
        _attach(db, _scan(None))
    other = _attach(db, _scan(None, "u"))
    for n in (held, other):
        scan_module._release(n)
    assert "SCOPE ?" in db.executed[-1][0]
    assert db.executed[-1][1] == ["s3://b/u/"]


def test_scans_that_share_one_storage_share_its_credentials_though_it_renews_them():
    db = _Db()
    keys = itertools.count()
    storage = SimpleNamespace(
        options=lambda: {"AWS_ACCESS_KEY_ID": f"k{next(keys)}", "AWS_SECRET_ACCESS_KEY": "x"}
    )
    names = [_attach(db, _scan("-", storage=storage)) for _ in range(2)]
    for n in names:
        scan_module._release(n)


def test_read_scan_takes_no_claim(tmp_path, monkeypatch):
    """`read_scan`'s database is its own, so it takes no claim."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from sverify._scan import Scan
    from sverify_duckdb.scan import read_scan

    calls = []

    def spy(db, scan, name, *, claim=True):
        calls.append(claim)

    monkeypatch.setattr(scan_module, "attach_secret", spy)
    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"k": [1]}), f)
    scan = Scan((str(f),), pa.schema([("k", pa.int64())]), storage=_scan("one").storage)
    assert read_scan(scan).num_rows == 1
    assert calls == [False]


def test_a_storage_that_was_freed_does_not_let_other_credentials_in():
    """The holder keeps its `Storage`, so a new one can't take its identity."""
    db = _Db()
    held = _attach(db, _scan("one"))
    for _ in range(50):
        with pytest.raises(RuntimeError, match="other S3 credentials"):
            _attach(db, _scan("two"))
    scan_module._release(held)


class _Native(Native):
    """A table DuckDB reads where it is, whose view holds a secret."""

    def __init__(self, key, db):
        import pyarrow as pa

        self.schema = pa.schema([("k", pa.int64())])
        self._key, self._db = key, db

    def readable(self):
        return True

    def attach(self, db, name, **kw):
        secret = _attach(self._db, _scan(self._key))
        return lambda: scan_module._release(secret)


def test_a_connection_that_goes_away_without_a_drop_releases_its_views():
    import gc

    from sverify_duckdb.engine import IbisTables

    db = _Db()
    for key in ("one", "two", "three"):
        tables = IbisTables()
        tables.put("t", _Native(key, db))
        assert scan_module._HELD
        del tables
        gc.collect()
        assert not scan_module._HELD


def test_a_forgotten_connection_that_is_not_collected_yet_does_not_block_a_claim():
    """A connection in a reference cycle is freed by the collector only: a conflict
    with it is looked at again after one collection."""
    import gc

    from sverify_duckdb.engine import IbisTables

    db = _Db()
    gc.disable()
    try:
        tables = IbisTables()
        tables.cycle = tables  # pyrefly: ignore[missing-attribute]
        tables.put("t", _Native("one", db))
        del tables
        assert scan_module._HELD
        scan_module._release(_attach(db, _scan("two")))
    finally:
        gc.enable()
    assert not scan_module._HELD


def test_a_live_connection_still_blocks_a_claim_after_the_collection():
    from sverify_duckdb.engine import IbisTables

    db = _Db()
    tables = IbisTables()
    tables.put("t", _Native("one", db))
    with pytest.raises(RuntimeError, match="other S3 credentials"):
        _attach(db, _scan("two"))
    tables.drop("t")
