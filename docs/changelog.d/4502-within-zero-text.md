### A zero tolerance shows in the text of `within`

`str(within(abs=0.0))` was `within()`, which reads as no tolerance. It is now
`within(abs=0.0)`, as `Lenses` labels and reports show it
([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).
