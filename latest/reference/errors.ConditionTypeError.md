## errors.ConditionTypeError


A condition over columns whose types do not compare, such as a


Usage

``` python
errors.ConditionTypeError()
```


[references](references.md#sverify.references) from an integer column to a date column: the data check's join would fail. Raised by [verify](verify.md#sverify.verify) before it proves anything. [sverify.errors.ConditionTypeError](errors.ConditionTypeError.md#sverify.errors.ConditionTypeError). A `TypeError`.
