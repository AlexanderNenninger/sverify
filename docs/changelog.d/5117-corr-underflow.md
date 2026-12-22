### Spark's correlation of tiny values raises instead of returning -1

On Spark, the correlation of finite values whose squared deviations underflow
returned `-1`, whatever the reference's number was. The engine gives NULL
there, and the clamp turned the NULL into `-1`. The written query now raises
"overflow to infinity", as it does where the engine gives NaN for finite values
(#5117).
