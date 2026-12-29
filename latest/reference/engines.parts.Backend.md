## engines.parts.Backend


What an engine supplies. A frame is the engine's lazy table; the


Usage

``` python
engines.parts.Backend()
```


schema is the Arrow schema of a weighted table, with [WEIGHT](engines.parts.WEIGHT.md#sverify.engines.parts.WEIGHT) where it has one.


## Methods

| Name | Description |
|----|----|
| [arrow()](#arrow) | [frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame) collected as an Arrow table in [schema](Node.schema.md#sverify.Node.schema). |
| [copies()](#copies) | The columns `names` of [frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame), each row as many times as its |
| [duplicates()](#duplicates) | How many copies beyond the first the keys `cols` of [frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame) have, |
| [filtered()](#filtered) | The rows of `left` whose [columns](types.Counterexample.md#sverify.types.Counterexample.columns) are (or, `anti`, are not) among |
| [frame()](#frame) | An Arrow table as a frame. |
| [kept_off_driver()](#kept_off_driver) | Why a whole state must not be read into the driver, where the |
| [measure()](#measure) | A part's rows and weight range, where the driver cannot read its |
| [negate()](#negate) | [frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame) with its weights negated. |
| [read()](#read) | The union of the parts as they lie, in the columns of [schema](Node.schema.md#sverify.Node.schema). |
| [remove()](#remove) | Deletes a part's directory. The default is a local directory; a |
| [run()](#run) | The merge plan over the frames `a` and `b`, with the names of |
| [sized()](#sized) | What the engine sets for the run that adds `parts` up, such as the |
| [split()](#split) | How many distinct values of [column](types.Issue.md#sverify.types.Issue.column) are at most `cutoff` in |
| [union()](#union) | The rows of the frames `a` and `b` (the same columns) as they lie. |
| [with_weight()](#with_weight) | [frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame) with a [WEIGHT](engines.parts.WEIGHT.md#sverify.engines.parts.WEIGHT) column of `weight` appended. |
| [write()](#write) | [frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame) (the columns of [schema](Node.schema.md#sverify.Node.schema), by position, in its types) |
| [write_files()](#write_files) | [frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame) (the columns of [schema](Node.schema.md#sverify.Node.schema), by position) written as Parquet |

------------------------------------------------------------------------


#### arrow()


[frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame) collected as an Arrow table in [schema](Node.schema.md#sverify.Node.schema).


Usage

``` python
arrow(frame, schema, *, merged=False)
```


------------------------------------------------------------------------


#### copies()


The columns `names` of [frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame), each row as many times as its


Usage

``` python
copies(frame, names)
```


weight (every weight is at least 1).


------------------------------------------------------------------------


#### duplicates()


How many copies beyond the first the keys `cols` of [frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame) have,


Usage

``` python
duplicates(frame, schema, cols, limit)
```


and up to [limit](errors.MemoryLimitError.md#sverify.errors.MemoryLimitError.limit) of its rows whose key occurs more than once, in [schema](Node.schema.md#sverify.Node.schema). Keys are equal as rows are: NULLs equal, one NaN, `-0.0` is `0.0`.


------------------------------------------------------------------------


#### filtered()


The rows of `left` whose [columns](types.Counterexample.md#sverify.types.Counterexample.columns) are (or, `anti`, are not) among


Usage

``` python
filtered(left, schema, columns, keys, *, anti)
```


the rows of the frame `keys`. NaN is one value, `-0.0` is `0.0` and NULL equals NULL.


------------------------------------------------------------------------


#### frame()


An Arrow table as a frame.


Usage

``` python
frame(table)
```


------------------------------------------------------------------------


#### kept_off_driver()


Why a whole state must not be read into the driver, where the


Usage

``` python
kept_off_driver()
```


session keeps it elsewhere (a cluster), else None: the driver may add a state up when no merge plan does (`sverify._state.Merger`), and list and read a part's files ([Part](engines.parts.Part.md#sverify.engines.parts.Part)).


------------------------------------------------------------------------


#### measure()


A part's rows and weight range, where the driver cannot read its


Usage

``` python
measure(path, weighted)
```


footers.


------------------------------------------------------------------------


#### negate()


[frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame) with its weights negated.


Usage

``` python
negate(frame)
```


------------------------------------------------------------------------


#### read()


The union of the parts as they lie, in the columns of [schema](Node.schema.md#sverify.Node.schema).


Usage

``` python
read(parts, schema)
```


------------------------------------------------------------------------


#### remove()


Deletes a part's directory. The default is a local directory; a


Usage

``` python
remove(path)
```


backend that writes to a URI deletes it there.


------------------------------------------------------------------------


#### run()


The merge plan over the frames `a` and `b`, with the names of


Usage

``` python
run(plan, schema, a, b)
```


[schema](Node.schema.md#sverify.Node.schema).


------------------------------------------------------------------------


#### sized()


What the engine sets for the run that adds `parts` up, such as the


Usage

``` python
sized(parts)
```


number of its shuffle partitions for their size. The default sets nothing.


------------------------------------------------------------------------


#### split()


How many distinct values of [column](types.Issue.md#sverify.types.Issue.column) are at most `cutoff` in


Usage

``` python
split(frame, column, cutoff)
```


[frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame), and the rows above it.


------------------------------------------------------------------------


#### union()


The rows of the frames `a` and `b` (the same columns) as they lie.


Usage

``` python
union(a, b)
```


------------------------------------------------------------------------


#### with_weight()


[frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame) with a [WEIGHT](engines.parts.WEIGHT.md#sverify.engines.parts.WEIGHT) column of `weight` appended.


Usage

``` python
with_weight(frame, weight)
```


------------------------------------------------------------------------


#### write()


[frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame) (the columns of [schema](Node.schema.md#sverify.Node.schema), by position, in its types)


Usage

``` python
write(frame, schema, path, *, merged=False)
```


written to the directory `path`. `merged`: the frame is the merge plan's result, whose weight sum may have left 64 bits (raise it). Returns how many rows the engine wrote, which the part's files must hold ([Part](engines.parts.Part.md#sverify.engines.parts.Part)), or None where the engine doesn't say.


------------------------------------------------------------------------


#### write_files()


[frame](engines.parts.Backend.md#sverify.engines.parts.Backend.frame) (the columns of [schema](Node.schema.md#sverify.Node.schema), by position) written as Parquet


Usage

``` python
write_files(frame, schema, directory)
```


files in `directory`, which the backend creates, never clearing one that exists: a sink's files ([Store.write_files](engines.Store.md#sverify.engines.Store.write_files)). Returns the files. Default: None, where the engine writes none.
