### The checker's profile label is compared under every semantics

`verify` compares the label of the profile the checker's verdict is under as the answer arrives, under every semantics. A verdict labelled with another profile raises `ValueError`, where under `semantics="portable"`, `"duckdb"` or `"substrait"` it was accepted before ([#4005](https://github.com/AlexanderNenninger/sverify/issues/4005)).
