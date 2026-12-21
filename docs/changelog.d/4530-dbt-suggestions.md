### `sverify-dbt suggest` keeps a model's package and version

- A suggested test goes to the relation the model reads, so two packages'
  models of one name each get their own suggestion
  ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).
- A test for a versioned model or a relation of another package is written as
  a comment that says where it would go, not as YAML that could land on the
  wrong model.
