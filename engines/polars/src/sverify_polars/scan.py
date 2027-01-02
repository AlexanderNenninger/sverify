"""Polars reads a `sverify._scan.Scan` (#173, native scans N4): the descriptor's
Parquet files as a lazy frame, on the streaming engine, without the table
passing through Arrow in the driver.

Route A of the design note (section 3.2), with public Polars API only:
`scan_parquet` over the files (grouped by how their columns are named: by field
id, by the table's physical names or by name), the partition values joined on
the file path, the positions a file lost anti-joined from a scan of that file
alone, equality deletes anti-joined with NULLs equal, and a cast of each column
to the type the Arrow route gives it. A column a file lacks is NULL; a file column whose type
does not widen to the schema's (`Scan.widens`) raises.
"""

from __future__ import annotations

import functools
import os
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import polars as pl
import polars.selectors as cs
import pyarrow as pa
import pyarrow.parquet as pq

from sverify.engines import Scan
from sverify.engines import UnsupportedError as Unsupported
from sverify.engines.parts import fresh
from sverify_duckdb.scan import without_ids

if TYPE_CHECKING:
    from sverify.engines import EqualityDelete

_FIELD_ID = b"PARQUET:field_id"


@functools.lru_cache(maxsize=10_000)
def _local_footer(file: str, _written: int, _size: int) -> pa.Schema:
    """`file`'s Parquet schema, kept for the next read of the table while the file stays as it
    was written."""
    return pq.read_schema(file)


class _Store:
    """Where the scan's files are: local, or in an object store with the
    scan's options, read when the scan is (ruling 445, C1 and Q4). Polars
    reads the files there itself; a file's footer, which has its columns'
    field ids, is read in this process through Arrow's S3 filesystem: one read
    of the file's tail per file and run (Q3)."""

    def __init__(self, scan: Scan):
        self._footers: dict[str, pa.Schema] = {}
        options = {} if scan.storage is None else scan.storage.options()
        #: The options as Polars's `storage_options` (object_store's keys).
        self.options = {k.lower(): v for k, v in options.items() if k.startswith("AWS_")} or None

    @functools.cached_property
    def _s3(self) -> Any:
        import pyarrow.fs as pafs

        o = self.options or {}
        endpoint = urlparse(o.get("aws_endpoint_url", ""))
        return pafs.S3FileSystem(
            access_key=o.get("aws_access_key_id"),
            secret_key=o.get("aws_secret_access_key"),
            session_token=o.get("aws_session_token"),
            region=o.get("aws_region"),
            endpoint_override=endpoint.netloc or None,
            scheme=endpoint.scheme or "https",
        )

    def footer(self, file: str) -> pa.Schema:
        """The Parquet schema of `file`, its field ids included, read once."""
        if (held := self._footers.get(file)) is None:
            if Scan.local_path(file) is not None:
                at = os.stat(file)
                held = _local_footer(file, at.st_mtime_ns, at.st_size)
            else:
                held = pq.read_schema(file.split("://", 1)[1], filesystem=self._s3)
            self._footers[file] = held
        return held


def lazy_scan(scan: Scan) -> pl.LazyFrame:
    """The scan's rows as a lazy frame in the dtypes of its Arrow schema, in
    the descriptor's file order. A scan with a `where` is refused: a source's
    `where` is DuckDB SQL (`sverify.io._common.filter_rows`), which Polars's SQL
    does not read alike."""
    if scan.where is not None:
        raise Unsupported(f"{scan.origin}: a `where` is DuckDB SQL, which Polars does not read")
    dtypes = pl.from_arrow(scan.schema.empty_table()).schema  # type: ignore[union-attr]
    if not scan.files:
        return pl.LazyFrame(schema=dtypes)
    deleted = scan.deleted_by_file()
    store = _Store(scan)
    names = {f: _renaming(f, store.footer(f), scan) for f in scan.files}
    # Files read together agree on the physical type of each column they read:
    # one `scan_parquet` of two types fails before the cast to the table's.
    kinds = {f: tuple(str(store.footer(f).field(c).type) for c in names[f]) for f in scan.files}
    values, constant = scan.partition_values(), scan.partition_columns()
    tag = fresh("__sverify_file", scan.schema.names)
    pieces = []
    for files in scan.runs(lambda f: (names[f], kinds[f])):
        here = dict(zip(constant, values.get(files[0], ()), strict=False))
        pieces.append(
            _read(files, names[files[0]], scan, store, dtypes, here, tag, deleted.get(files[0]))
        )
    lf = pl.concat(pieces, how="vertical")
    for e in scan.equality:
        lf = _equality(lf, e, store, dtypes, tag)
    return lf.drop(tag)


def _columns(file: str, schema: pa.Schema, scan: Scan) -> Iterator[tuple[pa.Field, pa.Field]]:
    """Each column of `file` (whose Parquet schema is `schema`) that the scan's schema has, and
    that one's."""
    ids = scan.field_ids is not None
    if ids and not any(_FIELD_ID in (f.metadata or {}) for f in schema):
        raise without_ids(scan, file)
    held: Any = scan.field_ids if ids else scan.physical or scan.schema.names
    names = dict(zip(map(str, held), scan.schema.names, strict=True))
    constant = set(scan.partition_columns())
    for f in schema:
        logical = names.get((f.metadata or {}).get(_FIELD_ID, b"").decode() if ids else f.name)
        if logical is not None and logical not in constant:
            yield f, scan.schema.field(logical)


def _renaming(file: str, schema: pa.Schema, scan: Scan) -> dict[str, str]:
    """`{physical: logical}` for the columns of `file` (whose Parquet schema is
    `schema`) the scan's schema has, and a refusal where a type does not widen."""
    out = {}
    for f, want in _columns(file, schema, scan):
        if not Scan.widens(f.type, want.type):
            raise Unsupported(
                f"{file}: column {want.name!r} is {f.type} in the file and {want.type} in the "
                f"table; declare the table's column with the file's type ({f.type}), or rewrite "
                "the file"
            )
        out[f.name] = want.name
    return out


def same_structs(scan: Scan) -> bool:
    """Whether each file has the structs of the scan's schema, at any depth. Where the table
    got or lost a field of one since, or widened it, the source reads the rows itself (#7131)."""
    if not any(pa.types.is_nested(f.type) for f in scan.schema) or not scan.readable():
        return True
    store = _Store(scan)
    try:
        return all(
            Scan.widens(f.type, want.type)
            for file in scan.files
            for f, want in _columns(file, store.footer(file), scan)
            if pa.types.is_nested(f.type)
        )
    except FileNotFoundError:  # gone from an object store, which the read says
        return True


def _read(
    files: list[str],
    names: dict[str, str],
    scan: Scan,
    store: _Store,
    dtypes: pl.Schema,
    constants: dict[str, Any],
    tag: str,
    positions: list[int] | None = None,
) -> pl.LazyFrame:
    """The rows of `files`, with their file in the column `tag` where it is one file."""
    pos = fresh("__sverify_pos", (c for f in files for c in store.footer(f).names))
    lf = pl.scan_parquet(
        files,
        row_index_name=pos if positions is not None else None,
        storage_options=store.options,
        glob=False,
        # A column the table dropped, or never had: only some of the files may have it, and
        # Polars takes the first file's columns (polars-scan-extra-columns, #6606).
        extra_columns="ignore",
    )
    if positions is not None:
        lf = lf.filter(~pl.col(pos).is_in(positions)).drop(pos)
    # With no column to read (all missing from the file, or all partition
    # constants) a projection of literals alone has one row: the file's row
    # numbers keep its height.
    lf = (
        lf.select(cs.by_name(*names)).rename(names)
        if names
        else lf.select(pl.int_range(pl.len()).alias(tag))
    )
    # The partition values are literals keyed by the descriptor's own file string:
    # no match between it and the path Polars reports can fail silently.
    return lf.with_columns(
        pl.lit(files[0] if len(files) == 1 else None, dtype=pl.String).alias(tag),
        *(
            (
                pl.lit(constants[c])
                if c in constants
                else cs.by_name(c)
                if c in names.values()
                else pl.lit(None)
            )
            .cast(dtypes[c])
            .alias(c)
            for c in scan.schema.names
        ),
    ).select(pl.col(tag), *(cs.by_name(c) for c in scan.schema.names))


def _equality(
    lf: pl.LazyFrame, e: EqualityDelete, store: _Store, dtypes: pl.Schema, tag: str
) -> pl.LazyFrame:
    """Rows of `e.applies_to` (by their file, the column `tag`) that match a row of
    the delete file on `e.columns` (NULLs equal) leave; the order of the rows stays."""
    hit = fresh("__sverify_hit", dtypes)
    delete = (
        pl.scan_parquet(e.file, storage_options=store.options, glob=False)
        .rename(dict(zip(_physical(e, store.footer(e.file)), e.columns, strict=True)))
        .select([cs.by_name(c).cast(dtypes[c]) for c in e.columns])
        .unique()
        .with_columns(pl.lit(True).alias(hit))
    )
    # Selectors, not `on=` names: a name is read as a wildcard or a regex there.
    keys = cs.by_name(*e.columns)
    joined = lf.join(
        delete, left_on=keys, right_on=keys, how="left", nulls_equal=True, maintain_order="left"
    )
    # A run of several unaffected files has no file tag: NULL is not in the list.
    gone = pl.col(tag).is_in(list(e.applies_to)).fill_null(False) & pl.col(hit).is_not_null()
    return joined.filter(~gone).drop(hit)


def _physical(e: EqualityDelete, schema: pa.Schema) -> list[str]:
    """The delete file's column names, by field id (`schema` is its own)."""
    by_id = {
        int(f.metadata[_FIELD_ID]): f.name for f in schema if f.metadata and _FIELD_ID in f.metadata
    }
    return [by_id[i] for i in e.ids]
