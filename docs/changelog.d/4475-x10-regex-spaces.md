### A space inside a regular expression no longer counts as an ASCII fact

Sverify read a text fact such as "ASCII only" from the way you wrote a
precondition, ignoring every space. A pattern with a space in it, such as
`~_.s.re_search("[^\x00-\x7f] ")`, was then taken for the ASCII fact, though
it admits other texts. Spaces inside a string literal now count
([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)).
