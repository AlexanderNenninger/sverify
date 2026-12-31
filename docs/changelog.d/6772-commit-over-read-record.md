### A job no longer takes a table back to an older state after another plan's commit

Two versions of a job may run at once around a deploy. Where one read more of the source and committed while the other
computed, the second replaced the newer rows by its older ones and reported `ok`; its next refresh brought them back
([#6772](https://github.com/AlexanderNenninger/sverify/issues/6772)). It now raises `ConcurrentWriteError` and writes
nothing, to the sink or to the quarantine table, as the docs say. Each refresh reads the sink's record before its
sources, and writes over no other plan's record but that one. The same holds for a job with another `app_id`.
