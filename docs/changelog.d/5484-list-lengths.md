### A number one off a list's length or position is proved

`cardinality(l) - 1` and `list_position(l, x) - 1` are proved not to overflow for a list of any
length: a list is assumed to have fewer than 2⁶² elements, more than an engine holds
([the size hypothesis](portable-semantics.md#overrides),
[#5484](https://github.com/AlexanderNenninger/sverify/issues/5484)). Ibis's `a.index(v)` no
longer needs a condition on the list's length or `unverified=True`.
