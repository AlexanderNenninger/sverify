### Iceberg tables that were read wrongly are read right, or refused

- A table that holds one data file twice (`add_files(..., check_duplicate_files=False)`) has its rows twice. A refresh
  added both copies again, and a first build read one ([#7125](https://github.com/AlexanderNenninger/sverify/issues/7125)).
- A column with a default for older files (`ADD COLUMN ... DEFAULT`, format v3) was `NULL` in the files written before
  it ([#7127](https://github.com/AlexanderNenninger/sverify/issues/7127)).
- After a column's type was widened, a source whose `where` reads the column went on with the rows that passed before.
  It now reads the table again ([#7130](https://github.com/AlexanderNenninger/sverify/issues/7130)).
- Polars refused a table with a struct that had gained, lost or widened a field, even if the node didn't read it
  ([#7131](https://github.com/AlexanderNenninger/sverify/issues/7131)).

An `IcebergSource` whose `where` reads a list or map column that the installed pyiceberg misreads is now refused, as a
node that reads the column already was ([#7129](https://github.com/AlexanderNenninger/sverify/issues/7129)). So is a
table with equality deletes if it also holds a file twice or has a column with such a default.
