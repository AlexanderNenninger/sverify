If you maintain an engine package, print or seal its manifest again. Sverify reads schema 2, and refuses a
file of schema 1 with both versions named. For a manifest you wrote by hand, set `header.schema` to 2, write
each entry of `functions.refused` as an object, and run `sverify manifest seal`:

```json
{"name": "reverse", "reason": "MyDB has no REVERSE", "ids": null, "issue": null}
```

`ids` are the facts that show the refusal, and `issue` is the number of sverify's issue that tracks it. Leave
both null for a function that your engine refuses for good
([#6904](https://github.com/AlexanderNenninger/sverify/issues/6904)).
