### A faulty engine plugin stops no other engine

- A record with a field of the wrong type, such as `built_for="20"` or `refuses=["md5"]`, is skipped with a warning that names the field. Some stopped every engine before, and others were taken as they were. A module that raises `SystemExit` as it's imported is skipped too, where it ended your program ([#6838](https://github.com/AlexanderNenninger/sverify/issues/6838)).
- `engines.installed(...)` leaves nothing registered if entering the block raises ([#6837](https://github.com/AlexanderNenninger/sverify/issues/6837)).
- If the check of a plugin's names breaks, every use of the engine raises, not only the first ([#6839](https://github.com/AlexanderNenninger/sverify/issues/6839)).
- A misnamed entry point no longer hides a correctly named one for the same record ([#6840](https://github.com/AlexanderNenninger/sverify/issues/6840)).
- A refused plugin is also refused where its SQL is read under another dialect's name, and where `to_sql()` names no engine ([#6841](https://github.com/AlexanderNenninger/sverify/issues/6841)).
- Where a record registered in code claims an installed engine's name, the refusal no longer says to uninstall it ([#6855](https://github.com/AlexanderNenninger/sverify/issues/6855)).
