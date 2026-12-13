### Ibis is capped below 13

sverify and sverify-dbt now require `ibis-framework>=12.0.0,<13`. The Ibis
producer reads Ibis's operations, so a new major release could change what a
plan means without anyone having tested it. The cap rises in the release that
tests the next Ibis
([#3582](https://github.com/AlexanderNenninger/sverify/issues/3582)).
