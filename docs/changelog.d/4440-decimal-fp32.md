### A decimal cast to FLOAT (fp32) is refused

([#4440](https://github.com/AlexanderNenninger/sverify/issues/4440))

- The checker read a decimal column's cast to `FLOAT` as a cast to `DOUBLE`,
  so `DECIMAL(9, 0)` 16777219 stayed 16777219.0, which a `FLOAT` does not
  hold. It is now refused like every other cast to `FLOAT` of a value that is
  not one.
