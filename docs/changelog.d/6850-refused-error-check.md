### A counterexample is dropped where the checker can't rule out an error

The search for counterexamples asks the checker whether a candidate raises an error. If the checker refused to answer, the search took that as "no error", and could show rows that the query never gives. It now drops the candidate ([#6850](https://github.com/AlexanderNenninger/sverify/issues/6850)).
