### sverify-dbt no longer proves a test that rests on a check dbt doesn't make

A model with a threshold filter on a double sum, such as `having sum(x) > 0.5`, is proved only where no group's sum lies within its rounding bound of the threshold. `Report.run` checks that on the data, and dbt runs the model itself, so nothing did. The model's tests and constraints are now `not_proved`, with the condition named, and `dbt build` keeps running them ([#5215](https://github.com/AlexanderNenninger/sverify/issues/5215)).
