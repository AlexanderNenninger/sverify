### sverify-dbt proves a Spark project's tests from Spark's own verdict

On a dbt-spark project, `sverify-dbt check` proved a test, and listed it as skippable, from the portable route's verdict while Spark's own profile left the model unproved (`Report.meaning`). A test now keeps the portable verdict only where Spark's profile leaves no option of the model open. Otherwise each test the portable route proves is not proved, with the reason `profile_open` and the options Spark's profile leaves open ([#3696](https://github.com/AlexanderNenninger/sverify/issues/3696)).
