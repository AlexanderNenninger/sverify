"""Windows paths, read on any platform (#183): a table's default name and the
local path of a `file:` URI. The Windows trial found both (#2263)."""

from __future__ import annotations

import os
from pathlib import PureWindowsPath

import pytest

from sverify._scan import file_uri_path, local_path
from sverify.io.delta import _basename, _file_uris


@pytest.mark.parametrize(
    ("uri", "name"),
    [
        (r"C:\Users\me\lake\orders", "orders"),
        (r"C:\Users\me\lake\orders" + "\\", "orders"),
        ("C:/Users/me/lake/orders.v2", "orders_v2"),
        (r"\\server\share\lake\orders", "orders"),
        ("/home/me/lake/orders/", "orders"),
        ("s3://bucket/lake/orders", "orders"),
        ("uc://main.sales.orders", "orders"),
    ],
)
def test_a_table_is_named_after_the_last_part_of_its_path(uri, name):
    assert _basename(uri) == name


@pytest.mark.parametrize(
    ("uri", "path"),
    [
        ("file:///tmp/db/t/data/a.parquet", "/tmp/db/t/data/a.parquet"),
        ("file://localhost/tmp/a.parquet", "/tmp/a.parquet"),
        ("file:///C:/Users/me/db/t/a.parquet", "C:/Users/me/db/t/a.parquet"),
        # An f-string of a Windows path: the drive and its backslashes are the
        # URI's host, which `urlparse` keeps apart from the path.
        (r"file://C:\Users\me\db/t/data/a.parquet", r"C:\Users\me\db/t/data/a.parquet"),
        ("file://C:/Users/me/a%20b.parquet", "C:/Users/me/a b.parquet"),
        ("file://server/share/t/a.parquet", "//server/share/t/a.parquet"),
    ],
)
def test_a_file_uri_keeps_its_drive_and_host(uri, path):
    assert file_uri_path(uri) == path


def test_a_windows_file_uri_names_the_file_under_its_drive():
    path = PureWindowsPath(file_uri_path(r"file://C:\Users\me\db/orders/data/a.parquet"))
    assert path.parts == ("C:\\", "Users", "me", "db", "orders", "data", "a.parquet")


@pytest.mark.skipif(os.name == "nt", reason="Windows reads another host as a UNC share")
def test_a_file_uri_on_another_host_is_no_local_path():
    """`file://otherhost/x` names a file on that host; `//otherhost/x` would
    read as `/otherhost/x` here, so it is no local path (the review of #2280)."""
    assert local_path("file://otherhost/share/x.parquet") is None
    assert local_path("file://localhost/tmp/x.parquet") == "/tmp/x.parquet"


@pytest.mark.parametrize(
    ("root", "path"),
    [
        ("/data/lake/orders", "../other/part-2.parquet"),
        ("/data/lake/orders", "/elsewhere/part-3.parquet"),
        ("/data/lake/orders", "file:///elsewhere/part-3.parquet"),
        ("/data/lake/orders", "../orders2/part-4.parquet"),
        ("s3://bucket/orders", "file:///elsewhere/part-3.parquet"),
        ("s3://bucket/orders", "s3://other-bucket/x.parquet"),
        ("s3://bucket/orders", "../../other-bucket/x.parquet"),
        ("s3://bucket/orders", "%2E%2E/%2E%2E/other-bucket/x.parquet"),
        ("s3://bucket/orders", "file:/elsewhere/part-3.parquet"),
    ],
)
def test_a_log_cannot_point_a_scan_outside_its_table(root, path):
    """A Delta log names its files, and the native scan reads them: one
    outside the table's directory, or outside its bucket, makes the read
    fall back (#3706)."""
    assert _file_uris(root, ["part-1.parquet", path]) is None


def test_the_files_of_a_table_keep_their_paths():
    root = "/data/lake/orders"
    got = _file_uris(
        root, ["part-1.parquet", "k=a%20b/part-2.parquet", "file:///data/lake/orders/p"]
    )
    assert got == {
        "part-1.parquet": "/data/lake/orders/part-1.parquet",
        "k=a%20b/part-2.parquet": "/data/lake/orders/k=a b/part-2.parquet",
        "file:///data/lake/orders/p": "/data/lake/orders/p",
    }
    # Delta allows absolute paths: in the table's bucket they stay.
    remote = _file_uris("s3://bucket/orders", ["p.parquet", "s3://bucket/shared/q.parquet"])
    assert remote == {
        "p.parquet": "s3://bucket/orders/p.parquet",
        "s3://bucket/shared/q.parquet": "s3://bucket/shared/q.parquet",
    }


def test_an_object_is_named_by_its_key():
    """The log and the table's URI are percent-encoded, a key isn't (#6300). A key of
    `a%20b` is `a%2520b` in the log, and is decoded once."""
    paths = ["k=a%2520b/p%23.parquet", "s3://bucket/my%20lake/k=%C3%BC%3F/p.parquet"]
    assert _file_uris("s3://bucket/my%20lake/orders", paths) == {
        paths[0]: "s3://bucket/my lake/orders/k=a%20b/p#.parquet",
        paths[1]: "s3://bucket/my lake/k=ü?/p.parquet",
    }
