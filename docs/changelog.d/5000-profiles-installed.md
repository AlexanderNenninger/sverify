### Register a plugin in code

`sverify.profiles.installed(*records)` registers plugin records for a `with`
block, as an installed package's entry points do. The records are checked
and may conflict as a package's are, and `sverify.engines.ENGINES` and
`sverify.sql.DIALECTS` name their engines while the block runs. A notebook
can try a plugin without installing its package (#5000).
