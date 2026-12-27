### A node over a decimal without known places keeps no state

A node that sums or groups by a decimal whose decimal places sverify doesn't know, such as
`(price * rate).sign()`, keeps no state per group: each refresh computes its view again and
writes what changed. A cast to a type with enough decimal places keeps the state
([#5678](https://github.com/AlexanderNenninger/sverify/issues/5678)).
