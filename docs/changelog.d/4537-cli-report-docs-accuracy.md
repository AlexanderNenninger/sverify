### The command line, report and dbt pages state what the code does

A review of the docs against the code corrected the command line's guide and
docstrings (`check` runs the file's top-level code, `contract export` takes
no `--format`, a dbt project has no default `--timeout`, `discover` reads
Python files only), the report's docstrings (`Route`'s fields, the
issue kinds, the notes and the evidence lines), the dbt pages (the exit
codes, the conditions each test becomes, incremental models), the report
JSON's format number in the stability page (6), and the engine pages
(Spark runs through a session, not `sv.connect`) (#4537).
