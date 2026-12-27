### Two reads of one S3 directory no longer use each other's credentials on DuckDB

DuckDB keeps one secret per scope for the whole database and takes the same one for every read, so two scans of one S3 directory with different credentials could each get the other's. A scan whose directory is held by a scan with other credentials now raises `RuntimeError` until that scan ends ([#6238](https://github.com/AlexanderNenninger/sverify/issues/6238)). Scans with the same credentials, and scans of other directories, run together as before.
