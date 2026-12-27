"""Two scans that read one S3 directory with different credentials don't hold their
secrets at once: DuckDB takes one secret of a scope for every read (#6238)."""

from types import SimpleNamespace
from typing import Any

import pytest

from sverify_duckdb import scan as scan_module
from sverify_duckdb.scan import attach_secret as _attach_secret


class _Db:
    def __init__(self):
        self.executed = []

    def execute(self, sql, params=None):
        self.executed.append((sql, params))


def attach_secret(db: _Db, scan: Any, name: str):
    """`attach_secret` with a stand-in for the connection and for the scan."""
    return _attach_secret(db, scan, name)  # pyrefly: ignore[bad-argument-type]


def _scan(key, files=("s3://b/t/a.parquet",)):
    """A scan with those credentials, or with none (the credential chain) for `key` None."""
    options = {} if key is None else {"AWS_ACCESS_KEY_ID": key, "AWS_SECRET_ACCESS_KEY": "x"}
    return SimpleNamespace(
        files=files, equality=(), storage=SimpleNamespace(options=lambda: options)
    )


def _release_all(names):
    for n in names:
        scan_module._release(n)


def test_other_credentials_for_a_held_scope_are_refused_until_it_is_released():
    db = _Db()
    attach_secret(db, _scan("one"), "s1")
    with pytest.raises(RuntimeError, match="other S3 credentials"):
        attach_secret(db, _scan("two"), "s2")
    assert not [e for e in db.executed if "s2" in e[0] and "CREATE" in e[0]]
    scan_module._release("s1")
    attach_secret(db, _scan("two"), "s2")
    scan_module._release("s2")
    assert not scan_module._HELD


def test_the_same_credentials_share_a_scope_and_it_is_held_until_the_last_release():
    db = _Db()
    attach_secret(db, _scan("one"), "s1")
    attach_secret(db, _scan("one"), "s2")
    scan_module._release("s1")
    with pytest.raises(RuntimeError, match="other S3 credentials"):
        attach_secret(db, _scan("two"), "s3")
    _release_all(["s2"])
    assert not scan_module._HELD


def test_another_directory_has_its_own_scope():
    db = _Db()
    attach_secret(db, _scan("one"), "s1")
    attach_secret(db, _scan("two", ("s3://b/u/a.parquet",)), "s2")
    _release_all(["s1", "s2"])
    assert not scan_module._HELD


def test_a_credential_chain_scan_and_a_scan_with_a_key_hold_different_scopes():
    db = _Db()
    attach_secret(db, _scan(None), "s1")
    attach_secret(db, _scan("one"), "s2")
    _release_all(["s1", "s2"])
    assert not scan_module._HELD


def test_two_credential_chain_scans_share_the_default_scope():
    db = _Db()
    attach_secret(db, _scan(None), "s1")
    attach_secret(db, _scan(None, ("s3://b/u/a.parquet",)), "s2")
    _release_all(["s1", "s2"])
    assert not scan_module._HELD
