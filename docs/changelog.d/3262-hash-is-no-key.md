### A `unique` of a hash says why it isn't proved

A `unique` of an `md5` or `sha256` column, such as a key from `dbt_utils.generate_surrogate_key`, isn't proved by a key of the columns it is computed from, since two values can have the same hash. The report used to say that no key on an input makes it one, which reads as if a test of those columns could. Now it says that the column is a hash. Where the result has every column the hash is computed from, it names them: a `unique` of those columns may be proved.

- sverify: `Postcondition.why` says so, and the new `Postcondition.hash_of` (`hash_of` in the report's JSON) has the columns.
- sverify-dbt: the `unique` test's reason says so, and names a `unique` or `dbt_utils.unique_combination_of_columns` test to add.

A model that groups by the hash alone, or keeps one row per hash, still has it as a proved key.

Keep the `unique` test on the key itself. The macro joins the values with `-`, so `('x-y', 'z')` and `('x', 'y-z')` have one key although the columns differ.
