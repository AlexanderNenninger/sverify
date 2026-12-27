### Ibis: `bucket`, `split`, and more of dates and lists

The Ibis front end reads four more forms
([#60](https://github.com/AlexanderNenninger/sverify/issues/60),
[#348](https://github.com/AlexanderNenninger/sverify/issues/348)):

- `x.bucket([0, 5, 10])` of numbers, with each of its options;
- `s.split(",")`, on DuckDB;
- `strftime` of a date, which is its midnight;
- `a.concat(b)` and `a.index(v)` of lists, on DuckDB. `concat` is NULL where a list is,
  and `index` counts from 0 and gives -1 where the value is missing. `index` is
  proved where a condition such as `_.a.length() <= 1000` bounds the length of the list.
  Elsewhere it runs only with `unverified=True` ([#5484](https://github.com/AlexanderNenninger/sverify/issues/5484)).
