"""The credentials each node uses (#778): by name, for reading or writing,
and whether the place lies inside what the credential may touch.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release. The
public name `CredentialUse` is re-exported by `sverify.io`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

from sverify.io._common import has_userinfo, public_uri
from sverify.io._secrets import Secret
from sverify.io._storage import Storage

Access = Literal["read", "write"]
Credentials = str | Secret | Storage | Sequence[str | Secret | Storage] | None
"""What `credentials=` takes on a source or sink: secrets by name or
reference, and `Storage`s, one or several."""

DEFAULT = "default chain"
"""The name of the credentials a store finds itself (environment, profile,
role, a CI job's OIDC login)."""
INLINE = "inline values"
"""The name of options or a token given as values: they travel with the
source or sink, and `sverify check` says so."""


@dataclass(frozen=True)
class CredentialUse:
    """One credential a node uses: its name, never a value.

    Attributes:
        table: The source's or sink's name.
        credential: The credential's name or reference (`sverify.io.Secret`),
            "default chain" for what the store finds itself, or "inline
            values" for options given as values.
        access: "read" or "write".
        location: Where: the table's URI, a catalog identifier or a server.
        in_scope: Whether `location` lies inside what the credential may
            read or write (`Storage(reads=, writes=)`), or None when that
            is not known.
    """

    table: str
    credential: str
    access: Access
    location: str | None = None
    in_scope: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        """The use as JSON values."""
        return {
            "table": self.table,
            "credential": self.credential,
            "access": self.access,
            "location": self.location,
            "in_scope": self.in_scope,
        }

    def __str__(self) -> str:
        where = f" ({self.location})" if self.location else ""
        out = f"{self.access}s {self.table}{where} with {self.credential}"
        return out + (" (outside its scope)" if self.in_scope is False else "")


def _given(obj: Any) -> str | None:
    """Where the source or sink is, as the user wrote it."""
    for attr in ("uri", "location", "identifier", "path"):
        v = getattr(obj, attr, None)
        if isinstance(v, str) and v:
            return v
    return None


def _inside(location: str, prefixes: tuple[str, ...]) -> bool:
    loc = location.rstrip("/") + "/"
    return any(loc.startswith(p if p.endswith("/") else p + "/") or loc == p for p in prefixes)


def _scope(storage: Storage, location: str | None, access: Access) -> bool | None:
    if location is None:
        return None
    reads, writes = storage.reads, storage.writes
    if access == "write":
        return None if writes is None else _inside(location, writes)
    if reads is None and writes is None:
        return None
    return _inside(location, (*(reads or ()), *(writes or ())))


def use(obj: Any, credential: str, access: Access, in_scope: bool | None = None) -> CredentialUse:
    """One use of `credential` by the source or sink `obj`, at its location."""
    given = _given(obj)
    location = None if given is None else public_uri(given)
    name = getattr(obj, "name", type(obj).__name__)
    return CredentialUse(name, credential, access, location, in_scope)


def store_uses(obj: Any, options: Any, access: Access) -> list[CredentialUse]:
    """The uses of an object store's `options` (a `Storage`, a mapping, a
    function or None), as `DeltaSource` and `DeltaSink` hold them."""
    if isinstance(options, Storage):
        u = use(obj, options.label, access)
        return [replace(u, in_scope=_scope(options, u.location, access))]
    if callable(options):
        return [use(obj, getattr(options, "__qualname__", type(options).__name__), access)]
    if isinstance(options, Mapping) and options:
        secrets = [v.ref for v in options.values() if isinstance(v, Secret)]
        return [use(obj, s, access) for s in secrets or [INLINE]]
    given = _given(obj)
    if given is not None and "://" in given and not has_userinfo(given):
        return [use(obj, DEFAULT, access)]
    return []


def uses(obj: Any, access: Access) -> list[CredentialUse]:
    """The credentials a source or sink uses, by name.

    sverify's own sources and sinks say theirs (`_credential_uses`). Any
    other is read for the `credentials` it declares: names, secrets, and
    `Storage`s, whose scope says whether its location is inside.

    Raises:
        TypeError: An object sverify doesn't know holds `storage_options`
            and declares no `credentials`: sverify reads only `credentials`.
    """
    own = getattr(obj, "_credential_uses", None)
    if own is not None:
        out: list[CredentialUse] = own(access)
    else:
        declared_ = getattr(obj, "credentials", None) or ()
        if getattr(obj, "storage_options", None) is not None and not declared_:
            name = getattr(obj, "name", type(obj).__name__)
            raise TypeError(
                f"{name}: sverify lists a custom source's or sink's credentials from "
                "`credentials=`, and no longer reads an attribute named `storage_options`: "
                "pass the `Storage` (or the secrets' names) as `credentials=`"
            )
        out = [
            store_uses(obj, c, access)[0]
            if isinstance(c, Storage)
            else use(obj, c.ref if isinstance(c, Secret) else str(c), access)
            for c in declared_
        ]
    given = _given(obj)
    if given is not None and has_userinfo(given) and all(u.credential != INLINE for u in out):
        out.append(use(obj, INLINE, access))
    return out


def declared(credentials: Credentials) -> tuple[Secret | Storage, ...]:
    """The `credentials=` a custom source or sink declares: secrets, by
    name or reference, and `Storage`s."""
    if credentials is None:
        return ()
    if isinstance(credentials, str | Secret | Storage):
        credentials = [credentials]
    return tuple(c if isinstance(c, Storage) else Secret(c) for c in credentials)
