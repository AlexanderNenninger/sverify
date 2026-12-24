### Ibis: `bucket`, `split`, and more of dates and lists

The Ibis front end reads four more forms
([#60](https://github.com/AlexanderNenninger/sverify/issues/60),
[#348](https://github.com/AlexanderNenninger/sverify/issues/348)):

- `x.bucket([0, 5, 10])` of numbers, with each of its options. A float32 column is compared
  with its edges at double precision, as in every comparison, where Ibis on DuckDB uses
  single precision
  ([#5483](https://github.com/AlexanderNenninger/sverify/issues/5483));
- `s.split(",")`, on DuckDB;
- `strftime` of a date, which is its midnight;
- `a.concat(b)` and `a.index(v)` of lists, on DuckDB. `concat` is NULL where a list is,
  and `index` counts from 0 and gives -1 where the value is missing. `index` runs only
  with `unverified=True`: it is not proved yet
  ([#5484](https://github.com/AlexanderNenninger/sverify/issues/5484)).
