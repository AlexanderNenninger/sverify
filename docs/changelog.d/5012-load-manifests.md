### A running checker loads engines from their manifests

`substrait-check --serve` takes `--load-manifests`: the texts of the installed engines' manifests, once and
before any other request. It answers for each with the manifest's seal or why it is refused, and
reports on the loaded engines beside sverify's own from then on. `--options`, `--realizability`,
`--lowering-table`, `--lift-table` and `--transfer` can be asked in `--serve` too. Loading manifests is a
preview until their format is final: the answer says so (`preview`), and a proof stated in a manifest
from outside counts as a test. The checker's protocol is 16
([#5012](https://github.com/AlexanderNenninger/sverify/issues/5012)).
