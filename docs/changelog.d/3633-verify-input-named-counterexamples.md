### A transform's input named `counterexamples` reaches `verify` by name

`ContractedTransform.verify(counterexamples=schema)` now passes the schema to a transform's input of that name, where it used to take it as the search budget and report the input missing. Such a transform searches with the default budget ([#3633](https://github.com/AlexanderNenninger/sverify/issues/3633)).
