### A refresh runs on the session it is given, also one that counts as false

`refresh(engine=session)`, `check_engine=session` and `assert_contract(engine=session)` ran on the default engine if the session object counts as false in Python, such as one with an empty `__len__`. They now use it. `Report.run` does since 0.12.2 ([#6017](https://github.com/AlexanderNenninger/sverify/issues/6017)).

### The pipeline template says to give each environment its own R2 bucket

An R2 API token reaches a whole bucket, so with one bucket for both stages, a preview's token can write the production tables. The enterprise guide now sets up a bucket for each environment. If you use the template with R2 and one bucket, do the same ([#5920](https://github.com/AlexanderNenninger/sverify/issues/5920)).
