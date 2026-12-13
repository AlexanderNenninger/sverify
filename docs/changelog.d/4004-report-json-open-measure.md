### A report read back from JSON keeps why a measure is open

A postcondition left unproved by an open measure (`QUANTILE_CONT`, a black
box) now carries its reason into the report's JSON as `open_measure`, and a
proved one carries `allowed`. `Report.from_json` reads both, so a report read
back gives the same reason and `why`
([#4004](https://github.com/AlexanderNenninger/sverify/issues/4004)). The
format stays 6: a reader of an earlier sverify ignores the new keys.
