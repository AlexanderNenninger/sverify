### A row with a duration can be set aside

A row that breaks a rule is now set aside also if it has a duration, or NaN or
an infinity in a map. Before, the refresh stopped with `Object of type object is
not JSON serializable`. A row whose struct has a field named `$cursor` was set
aside, but the next job couldn't read it back
([#6286](https://github.com/AlexanderNenninger/sverify/issues/6286)).
