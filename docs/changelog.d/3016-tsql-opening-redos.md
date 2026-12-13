### T-SQL lift: a script's opening read in linear time

The unpublished `sverify-fabric` package (#3016) reads the word a T-SQL
script opens with, which decides whether it is an incremental preamble, in
time linear in the script's length. A run of whitespace or comments before
it could take exponential time before. A word inside a comment no longer
counts as the opening.
