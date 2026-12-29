### A nightly or a docs deploy that fails halfway changes nothing

- **Nightly wheels:** if an upload fails, the wheels of that build are removed again, and
  sverify's own go up last, so an install doesn't meet half a build
  ([#6095](https://github.com/AlexanderNenninger/sverify/issues/6095)). A lookup of the tag
  that fails stops the run, where it could move the tag back to an older build
  ([#6097](https://github.com/AlexanderNenninger/sverify/issues/6097)).
- **Docs site:** it lists a release only once PyPI has every package of it, sverify-dbt and
  the engines too ([#6101](https://github.com/AlexanderNenninger/sverify/issues/6101)). The
  live site stays as it is where no release qualifies
  ([#6096](https://github.com/AlexanderNenninger/sverify/issues/6096)) or a tag was moved to a
  commit of another version
  ([#6102](https://github.com/AlexanderNenninger/sverify/issues/6102)).

### The API reference has a page for `sverify-snowflake`

It was missing beside the other engines' pages
([#6104](https://github.com/AlexanderNenninger/sverify/issues/6104)).
