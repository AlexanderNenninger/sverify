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
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq

from sverify.engines import Scan
from sverify.engines import UnsupportedError as Unsupported

if TYPE_CHECKING:
    from sverify.engines import EqualityDelete

_FILE, _POS, _HIT = "__sverify_file", "__sverify_pos", "__sverify_hit"
_FIELD_ID = b"PARQUET:field_id"


class _Store:
    """Where the scan's files are: local, or in an object store with the
    scan's options, read when the scan is (ruling 445, C1 and Q4). Polars
    reads the files there itself; a file's footer, which tells its columns by
    field id, is read in this process through Arrow's S3 filesystem: one read
    of the file's tail per file and run (Q3)."""

    def __init__(self, scan: Scan):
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
        """The Parquet schema of `file`, its field ids included."""
        if Scan.local_path(file) is not None:
            return pq.read_schema(file)
        at = urlparse(file)
        return pq.read_schema(at.netloc + at.path, filesystem=self._s3)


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
    deleted: dict[str, list[int]] = {}
    if scan.deleted is not None:
        for f, p in zip(
            scan.deleted.column("file").to_pylist(),
            scan.deleted.column("pos").to_pylist(),
            strict=True,
        ):
            deleted.setdefault(f, []).append(p)
    pieces = []
    store = _Store(scan)
    values = _partition_values(scan)
    for names, files in _runs(scan, store, deleted, values):
        here = dict(zip(_constant(scan), values.get(files[0], ()), strict=False))
        pieces.append(_read(files, names, scan, store, dtypes, here, deleted.get(files[0])))
    lf = pl.concat(pieces, how="vertical")
    for e in scan.equality:
        lf = _equality(lf, e, store, dtypes)
    return lf.drop(_FILE)


def _runs(
    scan: Scan, store: _Store, deleted: dict[str, list[int]], values: dict[str, tuple[Any, ...]]
) -> list[tuple[dict[str, str], list[str]]]:
    """The files in the descriptor's order, in runs that one scan reads: files
    named alike (`{physical name: logical name}`, by field id for Iceberg) and
    partitioned alike, none with deleted positions or under an equality delete,
    which are scanned alone: the file is tagged with the descriptor's own string,
    so no match between it and a path Polars reports can fail silently."""
    alone = set(deleted).union(*(e.applies_to for e in scan.equality))
    out: list[tuple[dict[str, str], list[str]]] = []
    keys: list[tuple[Any, ...]] = []
    for f in scan.files:
        names = _renaming(f, store.footer(f), scan)
        key = (names, values.get(f))
        if out and keys[-1] == key and f not in alone and out[-1][1][0] not in alone:
            out[-1][1].append(f)
        else:
            out.append((names, [f]))
            keys.append(key)
    return out


def _renaming(file: str, schema: pa.Schema, scan: Scan) -> dict[str, str]:
    """`{physical: logical}` for the columns of `file` (whose Parquet schema is
    `schema`) the scan's schema has, and a refusal where a type does not widen."""
    by_id = (
        None
        if scan.field_ids is None
        else {i: n for i, n in zip(scan.field_ids, scan.schema.names, strict=True)}
    )
    by_name = dict(zip(scan.physical or scan.schema.names, scan.schema.names, strict=True))
    out = {}
    for f in schema:
        if by_id is None:
            logical = by_name.get(f.name)
        else:
            raw = (f.metadata or {}).get(_FIELD_ID)
            logical = by_id.get(int(raw)) if raw is not None else None
        if logical is None or logical in _constant(scan):
            continue
        want = scan.schema.field(logical).type
        if not Scan.widens(f.type, want):
            raise Unsupported(
                f"{file}: column {logical!r} is {f.type} in the file and {want} in the table; "
                f"declare the table's column with the file's type ({f.type}), or rewrite the file"
            )
        out[f.name] = logical
    return out


def _constant(scan: Scan) -> list[str]:
    """The partition columns: their values are the log's, one per file."""
    if scan.partitions is None:
        return []
    return [c for c in scan.partitions.column_names if c != "file"]


def _partition_values(scan: Scan) -> dict[str, tuple[Any, ...]]:
    """Each file's partition values, in the order of `_constant`, keyed by the
    descriptor's own file string. A file the descriptor has no values for
    raises: its partition columns would be NULL."""
    if scan.partitions is None:
        return {}
    cols = [scan.partitions.column(c).to_pylist() for c in _constant(scan)]
    out = dict(
        zip(scan.partitions.column("file").to_pylist(), zip(*cols, strict=True), strict=True)
    )
    if missing := [f for f in scan.files if f not in out]:
        raise ValueError(f"{scan.origin}: no partition values for {missing[0]}")
    return out


def _read(
    files: list[str],
    names: dict[str, str],
    scan: Scan,
    store: _Store,
    dtypes: pl.Schema,
    constants: dict[str, Any],
    positions: list[int] | None = None,
) -> pl.LazyFrame:
    lf = pl.scan_parquet(
        files,
        row_index_name=_POS if positions is not None else None,
        storage_options=store.options,
    )
    if positions is not None:
        lf = lf.filter(~pl.col(_POS).is_in(positions)).drop(_POS)
    lf = lf.select(*names).rename(names)
    # The partition values are literals keyed by the descriptor's own file string:
    # no match between it and the path Polars reports can fail silently.
    return lf.select(
        pl.lit(files[0] if len(files) == 1 else None, dtype=pl.String).alias(_FILE),
        *(
            (
                pl.lit(constants[c])
                if c in constants
                else pl.col(c)
                if c in names.values()
                else pl.lit(None)
            )
            .cast(dtypes[c])
            .alias(c)
            for c in scan.schema.names
        ),
    )


def _equality(
    lf: pl.LazyFrame, e: EqualityDelete, store: _Store, dtypes: pl.Schema
) -> pl.LazyFrame:
    """Rows of `e.applies_to` that match a row of the delete file on `e.columns`
    (NULLs equal) leave; the order of the rows stays."""
    delete = (
        pl.scan_parquet(e.file, storage_options=store.options)
        .rename(dict(zip(_physical(e, store.footer(e.file)), e.columns, strict=True)))
        .select([pl.col(c).cast(dtypes[c]) for c in e.columns])
        .unique()
        .with_columns(pl.lit(True).alias(_HIT))
    )
    joined = lf.join(
        delete, on=list(e.columns), how="left", nulls_equal=True, maintain_order="left"
    )
    gone = pl.col(_FILE).is_in(list(e.applies_to)) & pl.col(_HIT).is_not_null()
    return joined.filter(~gone).drop(_HIT)


def _physical(e: EqualityDelete, schema: pa.Schema) -> list[str]:
    """The delete file's column names, by field id (`schema` is its own)."""
    by_id = {
        int(f.metadata[_FIELD_ID]): f.name for f in schema if f.metadata and _FIELD_ID in f.metadata
    }
    return [by_id[i] for i in e.ids]
