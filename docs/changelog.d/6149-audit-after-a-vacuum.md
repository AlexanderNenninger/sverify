### An audit goes on where a source's old files are gone

`refresh(audit=True)` stopped with DuckDB's `No files found that match the pattern` where the job had resumed from its sink and a Delta or Iceberg source on local files had been vacuumed or created again since ([#6149](https://github.com/AlexanderNenninger/sverify/issues/6149)). The sink stayed as it was. A refresh without the audit went on, but a job that restarts and audits each time never did. The audit can't compare the stored rows with a version whose files are gone. The report now says so, the node is computed again from the new version, and the audit checks that result.

A refresh also goes on where only an old equality-delete file of an Iceberg table is gone ([#5844](https://github.com/AlexanderNenninger/sverify/issues/5844), part of [#5739](https://github.com/AlexanderNenninger/sverify/issues/5739)).
