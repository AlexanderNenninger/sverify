"""`public_uri` and `has_userinfo` (#887, #3704): what a recorded URI keeps.
Every credential here is a test value."""

from __future__ import annotations

import pytest

from sverify.io._common import has_userinfo, public_uri

ACCOUNT = "account.dfs.core.windows.net/p"


@pytest.mark.parametrize(
    "uri, public, userinfo",
    [
        ("s3://bucket/marts/orders", "s3://bucket/marts/orders", False),
        ("s3://KEY:pw@bucket/tbl?versionId=3#frag", "s3://bucket/tbl", True),
        ("https://token@host:8443/x", "https://host:8443/x", True),
        (f"abfss://container@{ACCOUNT}", f"abfss://container@{ACCOUNT}", False),
        (f"abfss://container:pw@{ACCOUNT}", f"abfss://container@{ACCOUNT}", True),
        ("/local/path@v2", "/local/path@v2", False),
        ("file:///data/a@b/orders", "file:///data/a@b/orders", False),
        # An object store's path is the table's identity: an '@' in it stays, and
        # two tables stay two.
        ("s3://bucket/a@b/t", "s3://bucket/a@b/t", False),
        ("s3://x/a@b/t", "s3://x/a@b/t", False),
        ("s3://y/c@b/t", "s3://y/c@b/t", False),
        ("gs://b/t?v=a@b", "gs://b/t", False),
        ("s3://KEY:pw@bucket/a@b/t", "s3://bucket/a@b/t", True),
        (f"abfss://container@{ACCOUNT}/a@b", f"abfss://container@{ACCOUNT}/a@b", False),
        ("db.events", "db.events", False),
        # A password with '/', '?' or '#' left unescaped: a URL parser ends the
        # authority there, and the userinfo still ends at the last '@' (#3704).
        ("s3://KEY:abc/def@bucket/tbl", "s3://bucket/tbl", True),
        ("grpc://u:pa?ss@host:8815", "grpc://host:8815", True),
        ("https://u:p#ss@host/x", "https://host/x", True),
        ("s3://KEY:123/abc@bucket/tbl", "s3://bucket/tbl", True),
        ("https://u:a@b/c@host/x", "https://host/x", True),
        (f"abfss://container:p/w@{ACCOUNT}", f"abfss://container@{ACCOUNT}", True),
    ],
)
def test_a_recorded_uri_has_no_userinfo(uri, public, userinfo):
    assert public_uri(uri) == public
    assert has_userinfo(uri) is userinfo
