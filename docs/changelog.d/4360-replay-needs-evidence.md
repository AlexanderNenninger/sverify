### The dbt replay counts a proof beside a test dbt did not run as unsound

A replay that records a proved test whose dbt status is `skipped`, or that has no result in dbt's run, now marks it `unsound`, as for a test that fails: the ledger holds no evidence that dbt checked it. CI's replay step fails on it ([#4360](https://github.com/AlexanderNenninger/sverify/issues/4360), V18).
