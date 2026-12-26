### The Delta DAT test downloads its release more robustly

CI caches the Delta Acceptance Testing release, and the test retries a refused or failed download (403, 429, 5xx) before it fails the run with the URL ([#6000](https://github.com/AlexanderNenninger/sverify/issues/6000)).
