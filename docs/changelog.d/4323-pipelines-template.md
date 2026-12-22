### Pipelines template: fixes from the Codex review

The pipelines template follows what the code does
([#4323](https://github.com/AlexanderNenninger/sverify/issues/4323)). An
unknown catalog data mode stops the run instead of publishing rows. A stored
node name that two nodes share shows no proof summary. A chart with a `NULL`
or numeric axis value no longer fails or sorts as text. A held run's alert
carries its explanation, and a failed publishing step no longer reads as
"sverify never ran".
