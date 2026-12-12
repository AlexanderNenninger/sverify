### `UnsupportedError.hint`, and `sv.sql` keeps the fields of the lift's refusal

`sverify.errors.UnsupportedError` has a `hint`: what to do instead, as the end of the message says it, where the refusal gives one. A refusal `sv.sql` raises carries the lift's `construct`, `sql` and `hint` as well as its `issue`, where it carried the message and the issue only ([#3682](https://github.com/AlexanderNenninger/sverify/issues/3682)).
