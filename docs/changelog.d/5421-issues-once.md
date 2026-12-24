### Checking a `GROUP BY` of many measures takes less time

For each output column the checker described the aggregate below it again, and compared every pair
of its measures. It does so once for each node now, and only for measures that can relate. No
verdict changes ([#5421](https://github.com/AlexanderNenninger/sverify/issues/5421)).
