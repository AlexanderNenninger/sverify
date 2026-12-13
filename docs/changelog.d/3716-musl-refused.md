### Installing on musl Linux stops with a message

`pip install sverify` on musl Linux (Alpine), or on a glibc older than 2.17, finds no wheel and falls back to the sdist. Its build now stops at once with a message naming the supported platforms and `SVERIFY_BUILD_FROM_SOURCE=1`, instead of starting a full `lake build` ([#3716](https://github.com/AlexanderNenninger/sverify/issues/3716)).
