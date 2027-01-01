A plugin's row counts as proved only by a theorem that sverify lists for it.
`#check_engine_profiles` and the load of a manifest refuse a row, or a claim about reruns, whose theorem
sverify doesn't list for that option, a theorem of the package's own included. The load also refuses a
theorem about one engine, such as `Rel.spark_sound`, for an engine with another lowering. Write such
evidence as `.tested`, with the facts it rests on
([#6862](https://github.com/AlexanderNenninger/sverify/issues/6862)).
