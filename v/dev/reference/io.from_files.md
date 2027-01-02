## io.from_files()


A source that reads the files dropped in a directory: each refresh


Usage

``` python
io.from_files(
    path,
    *,
    format="parquet",
    name,
    schema=None,
    filesystem=None,
    credentials=None
)
```


reads the files that are new since the last, and appends their rows. The cursor is the list of files read.

This assumes files are only added, and never changed: a file changed after it was read is not noticed, except by `refresh(audit=True)`, which reads the files read so far again and compares.

A file may be deleted, or archived outside the directory, once every node that reads the source has stored it. One that is renamed, merged or moved inside it counts as new, and its rows are stored a second time. A read raises [SinkKept](errors.SinkKept.md#sverify.errors.SinkKept) where a file was moved to a subfolder of its folder, as subfolders are read too. After a file is gone, the nodes keep what was computed from it, also after a restart, whose report counts such files. Without them a node can go on, but it can't be built again, so these raise an error and write nothing: new rows for a group that has rows of a removed file, a restart that has to compute the node again from its record's files, a restart over a file that went before each node of the job had read it, and `refresh(audit=True)`. Put the files back to go on. A file that comes back isn't read twice. If the whole directory moved, a restart raises [SinkKept](errors.SinkKept.md#sverify.errors.SinkKept).


## Parameters


`path: str`  
The directory, as a path or a URI such as `s3://bucket/drop`.

`format: str = ``"parquet"`  
The files' format and suffix, as `pyarrow.dataset` names it: `"parquet"` (the default), `"csv"`, `"feather"`, `"json"`.

`name: str`  
The table's name in the plans that read it.

`schema: pa.Schema | None = None`  
The table's schema, if the directory may start empty, or if the files differ: without it a file with other columns than the first files (also fields of a struct), such as a JSON file that leaves out an optional key, raises `ValueError`, and so does a double in a file where the first files had a float. Default: that of the first files.

`filesystem: Any = None`  
A `pyarrow.fs.FileSystem` to read `path` with, such as one with credentials. Default: the one `path`'s URI names, with its default credentials (environment, profile, role).

`credentials: Credentials = None`  
The secrets `filesystem` was built with, by name or reference ([sverify.io.Secret](io.Secret.md#sverify.io.Secret)) or a [Storage](io.Storage.md#sverify.io.Storage), so reports list them. Default: none.


## Returns

The source.
